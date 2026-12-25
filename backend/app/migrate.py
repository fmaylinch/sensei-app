from __future__ import annotations

from sqlalchemy import inspect, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import ProgrammingError

from app.models import LEGACY_USER_ID

USER_TABLES = ("words", "grammar_points", "practice_queue", "app_settings")
_EXPECTED_TABLES = (*USER_TABLES, "user_api_tokens", "review_history")
_PRACTICE_SRS_COLUMNS = ("next_review_at", "last_rating", "easy_streak", "review_count")

# Arbitrary but stable key so concurrent Vercel cold starts serialize schema work.
# Must use pg_advisory_xact_lock (transaction-scoped), never session-level
# pg_advisory_lock — session locks are unsafe with Neon PgBouncer transaction pooling.
_MIGRATION_LOCK_KEY = 874_201_336

# One round-trip on one connection: NullPool cold starts must not open ~30 TLS
# sessions just to learn the schema is already current.
_POSTGRES_SCHEMA_NEEDS_WORK_SQL = text(
    """
    SELECT (
      (
        SELECT COUNT(*)::int
        FROM information_schema.tables
        WHERE table_schema = 'public'
          AND table_name IN (
            'words', 'grammar_points', 'practice_queue', 'app_settings',
            'user_api_tokens', 'review_history'
          )
      ) < 6
      OR (
        SELECT COUNT(*)::int
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name = 'app_settings'
          AND column_name IN ('generation_mode', 'prompt_templates')
      ) < 2
      OR (
        SELECT COUNT(*)::int
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name = 'practice_queue'
          AND column_name IN (
            'next_review_at', 'last_rating', 'easy_streak', 'review_count'
          )
      ) < 4
      OR (
        SELECT COUNT(*)::int
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name IN ('words', 'grammar_points', 'practice_queue', 'app_settings')
          AND column_name = 'user_id'
          AND is_nullable = 'NO'
          AND column_default ILIKE '%legacy%'
      ) < 4
      OR EXISTS (
        SELECT 1
        FROM pg_constraint c
        JOIN pg_namespace n ON n.oid = c.connamespace
        WHERE n.nspname = 'public'
          AND c.conname IN ('uq_words_surface', 'uq_grammar_name')
      )
      OR EXISTS (
        SELECT 1
        FROM pg_indexes
        WHERE schemaname = 'public'
          AND indexname IN ('uq_words_surface', 'uq_grammar_name')
      )
      OR (
        SELECT COUNT(*)::int
        FROM (
          SELECT indexname AS name
          FROM pg_indexes
          WHERE schemaname = 'public'
            AND indexname IN (
              'uq_words_user_surface', 'uq_grammar_user_name', 'uq_app_settings_user_id'
            )
          UNION
          SELECT c.conname AS name
          FROM pg_constraint c
          JOIN pg_namespace n ON n.oid = c.connamespace
          WHERE n.nspname = 'public'
            AND c.conname IN (
              'uq_words_user_surface', 'uq_grammar_user_name', 'uq_app_settings_user_id'
            )
        ) required_uniques
      ) < 3
      OR (
        SELECT COUNT(*)::int
        FROM pg_indexes
        WHERE schemaname = 'public'
          AND indexname IN (
            'ix_words_user_id',
            'ix_grammar_points_user_id',
            'ix_practice_queue_user_id',
            'ix_app_settings_user_id'
          )
      ) < 4
      OR EXISTS (SELECT 1 FROM words WHERE user_id IS NULL OR user_id = '' LIMIT 1)
      OR EXISTS (
        SELECT 1 FROM grammar_points WHERE user_id IS NULL OR user_id = '' LIMIT 1
      )
      OR EXISTS (
        SELECT 1 FROM practice_queue WHERE user_id IS NULL OR user_id = '' LIMIT 1
      )
      OR EXISTS (
        SELECT 1 FROM app_settings WHERE user_id IS NULL OR user_id = '' LIMIT 1
      )
      OR EXISTS (
        SELECT 1 FROM practice_queue WHERE consumed_at IS NOT NULL LIMIT 1
      )
    ) AS needs_work
    """
)


def _schema_needs_work(engine: Engine) -> bool:
    """Fast read-only check: True when create_all or legacy migrations are still needed."""
    if engine.dialect.name == "postgresql":
        return _postgres_schema_needs_work(engine)
    return _sqlite_schema_needs_work(engine)


def _postgres_schema_needs_work(engine: Engine) -> bool:
    """Single-query, single-connection readiness check for NullPool / Vercel cold starts."""
    with engine.connect() as connection:
        try:
            needs_work = connection.execute(_POSTGRES_SCHEMA_NEEDS_WORK_SQL).scalar_one()
        except ProgrammingError:
            # Missing tables/columns make the EXISTS(...) arms fail to plan — treat as needs work.
            return True
    return bool(needs_work)


def _sqlite_schema_needs_work(engine: Engine) -> bool:
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    if not set(_EXPECTED_TABLES).issubset(tables):
        return True

    app_columns = {column["name"] for column in inspector.get_columns("app_settings")}
    if not {"generation_mode", "prompt_templates"}.issubset(app_columns):
        return True

    for table in USER_TABLES:
        column_infos = {info["name"]: info for info in inspector.get_columns(table)}
        if "user_id" not in column_infos:
            return True

    if _unique_constraints_need_work(engine):
        return True

    for table in USER_TABLES:
        if f"ix_{table}_user_id" not in _index_names(engine, table):
            return True

    for table in USER_TABLES:
        if _needs_null_user_id_backfill(engine, table):
            return True

    if _needs_consumed_at_clear(engine):
        return True

    if "review_history" not in tables:
        return True

    practice_columns = _columns(engine, "practice_queue")
    if not set(_PRACTICE_SRS_COLUMNS).issubset(practice_columns):
        return True

    return False


def _unique_constraints_need_work(engine: Engine) -> bool:
    if engine.dialect.name == "sqlite":
        return _sqlite_uniques_need_rebuild(engine)

    statements = [
        ("words", "uq_words_surface", "uq_words_user_surface"),
        ("grammar_points", "uq_grammar_name", "uq_grammar_user_name"),
        ("app_settings", None, "uq_app_settings_user_id"),
    ]
    for table, old_name, new_name in statements:
        if table not in _table_names(engine):
            continue
        existing = _unique_constraint_names(engine, table)
        index_names = _index_names(engine, table)
        if old_name and old_name in existing:
            return True
        if new_name not in existing and new_name not in index_names:
            return True
    return False


def _sqlite_uniques_need_rebuild(engine: Engine) -> bool:
    tables = _table_names(engine)
    if "words" in tables:
        words_uniques = _unique_column_sets(engine, "words")
        if ("surface",) in words_uniques or ("user_id", "surface") not in words_uniques:
            return True
    if "grammar_points" in tables:
        grammar_uniques = _unique_column_sets(engine, "grammar_points")
        if ("name",) in grammar_uniques or ("user_id", "name") not in grammar_uniques:
            return True
    if "app_settings" in tables:
        settings_uniques = _unique_column_sets(engine, "app_settings")
        if ("user_id",) not in settings_uniques:
            return True
    return False


def _needs_consumed_at_clear(engine: Engine) -> bool:
    if "practice_queue" not in _table_names(engine):
        return False
    if "consumed_at" not in _columns(engine, "practice_queue"):
        return False
    with engine.connect() as connection:
        row = connection.execute(
            text("SELECT 1 FROM practice_queue WHERE consumed_at IS NOT NULL LIMIT 1")
        ).first()
    return row is not None


def _run_with_postgres_xact_lock(engine: Engine, work) -> None:
    """Serialize schema work with a transaction-scoped advisory lock (PgBouncer-safe)."""
    with engine.begin() as connection:
        connection.execute(
            text("SELECT pg_advisory_xact_lock(:key)"),
            {"key": _MIGRATION_LOCK_KEY},
        )
        # Another cold-start worker may have finished while we waited.
        if not _schema_needs_work(engine):
            return
        work(connection)


def migrate_schema(engine: Engine) -> None:
    """Idempotently upgrade v1 tables to the multi-user schema."""
    if not _schema_needs_work(engine):
        return

    if engine.dialect.name == "postgresql":
        _run_with_postgres_xact_lock(engine, lambda _connection: _migrate_schema_unlocked(engine))
        return

    _migrate_schema_unlocked(engine)


def _migrate_schema_unlocked(engine: Engine) -> None:
    _ensure_settings_columns(engine)
    _ensure_user_id_columns(engine)
    _backfill_user_ids(engine)
    _ensure_user_api_tokens_table(engine)
    _replace_unique_constraints(engine)
    _ensure_user_id_indexes(engine)
    _clear_practice_queue_consumed_at(engine)
    _ensure_practice_srs_columns(engine)
    _ensure_review_history_table(engine)


def ensure_schema(engine: Engine) -> None:
    """Create missing tables then run idempotent migrations when needed.

    Normal cold starts take the lock-free fast path when the schema is already
    current (zero locks, zero DDL). Only first-boot / legacy upgrades acquire a
    Postgres transaction-scoped advisory lock.
    """
    from app.database import Base

    if not _schema_needs_work(engine):
        return

    def _apply(_connection: Connection | None = None) -> None:
        Base.metadata.create_all(bind=engine)
        _migrate_schema_unlocked(engine)

    if engine.dialect.name == "postgresql":
        _run_with_postgres_xact_lock(engine, _apply)
        return

    _apply()


def _table_names(engine: Engine) -> set[str]:
    return set(inspect(engine).get_table_names())


def _columns(engine: Engine, table: str) -> set[str]:
    inspector = inspect(engine)
    if table not in inspector.get_table_names():
        return set()
    return {column["name"] for column in inspector.get_columns(table)}


def _column_info(engine: Engine, table: str, column: str) -> dict | None:
    inspector = inspect(engine)
    if table not in inspector.get_table_names():
        return None
    for info in inspector.get_columns(table):
        if info["name"] == column:
            return info
    return None


def _ensure_settings_columns(engine: Engine) -> None:
    if "app_settings" not in _table_names(engine):
        return
    columns = _columns(engine, "app_settings")
    with engine.begin() as connection:
        if "generation_mode" not in columns:
            connection.execute(text(
                "ALTER TABLE app_settings ADD COLUMN generation_mode VARCHAR(32) "
                "DEFAULT 'auto' NOT NULL"
            ))
        if "prompt_templates" not in columns:
            connection.execute(text("ALTER TABLE app_settings ADD COLUMN prompt_templates JSON"))


def _ensure_user_id_columns(engine: Engine) -> None:
    dialect = engine.dialect.name
    for table in USER_TABLES:
        if table not in _table_names(engine):
            continue
        if "user_id" in _columns(engine, table):
            continue
        with engine.begin() as connection:
            if dialect == "sqlite":
                connection.execute(
                    text(
                        f"ALTER TABLE {table} ADD COLUMN user_id VARCHAR(64) "
                        f"DEFAULT '{LEGACY_USER_ID}'"
                    )
                )
            else:
                connection.execute(
                    text(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS user_id VARCHAR(64)")
                )


def _needs_null_user_id_backfill(engine: Engine, table: str) -> bool:
    with engine.connect() as connection:
        row = connection.execute(
            text(f"SELECT 1 FROM {table} WHERE user_id IS NULL OR user_id = '' LIMIT 1")
        ).first()
    return row is not None


def _user_id_needs_not_null(engine: Engine, table: str) -> bool:
    info = _column_info(engine, table, "user_id")
    if info is None:
        return False
    return bool(info.get("nullable", True))


def _user_id_needs_default(engine: Engine, table: str) -> bool:
    """Return True when Postgres user_id still lacks the legacy server default."""
    if engine.dialect.name == "sqlite":
        return False
    info = _column_info(engine, table, "user_id")
    if info is None:
        return False
    default = info.get("default")
    if default is None:
        return True
    normalized = str(default).lower().replace("::character varying", "").replace("'", "")
    return LEGACY_USER_ID not in normalized


def _backfill_user_ids(engine: Engine) -> None:
    dialect = engine.dialect.name
    for table in USER_TABLES:
        if table not in _table_names(engine) or "user_id" not in _columns(engine, table):
            continue

        if _needs_null_user_id_backfill(engine, table):
            with engine.begin() as connection:
                connection.execute(
                    text(
                        f"UPDATE {table} SET user_id = :legacy "
                        "WHERE user_id IS NULL OR user_id = ''"
                    ),
                    {"legacy": LEGACY_USER_ID},
                )

        if dialect == "sqlite":
            continue

        # AccessExclusiveLock ALTERs only when the column is still nullable / missing default.
        if _user_id_needs_not_null(engine, table):
            with engine.begin() as connection:
                connection.execute(text(f"ALTER TABLE {table} ALTER COLUMN user_id SET NOT NULL"))
        if _user_id_needs_default(engine, table):
            with engine.begin() as connection:
                connection.execute(
                    text(f"ALTER TABLE {table} ALTER COLUMN user_id SET DEFAULT '{LEGACY_USER_ID}'")
                )


def _ensure_user_api_tokens_table(engine: Engine) -> None:
    if "user_api_tokens" in _table_names(engine):
        return
    dialect = engine.dialect.name
    timestamp = "TIMESTAMP" if dialect == "sqlite" else "TIMESTAMPTZ"
    serial = "INTEGER PRIMARY KEY" if dialect == "sqlite" else "SERIAL PRIMARY KEY"
    with engine.begin() as connection:
        connection.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS user_api_tokens (
                    id {serial},
                    user_id VARCHAR(64) NOT NULL,
                    name VARCHAR(120) NOT NULL,
                    token_prefix VARCHAR(24) NOT NULL,
                    token_hash VARCHAR(64) NOT NULL,
                    created_at {timestamp} NOT NULL,
                    last_used_at {timestamp},
                    revoked_at {timestamp},
                    UNIQUE (token_hash)
                )
                """
            )
        )
        connection.execute(
            text("CREATE INDEX IF NOT EXISTS ix_user_api_tokens_user_id ON user_api_tokens (user_id)")
        )
        connection.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_user_api_tokens_token_hash "
                "ON user_api_tokens (token_hash)"
            )
        )


def _unique_constraint_names(engine: Engine, table: str) -> set[str]:
    inspector = inspect(engine)
    names: set[str] = set()
    try:
        for constraint in inspector.get_unique_constraints(table):
            name = constraint.get("name")
            if name:
                names.add(name)
    except NotImplementedError:
        pass
    try:
        for index in inspector.get_indexes(table):
            if index.get("unique") and index.get("name"):
                names.add(index["name"])
    except NotImplementedError:
        pass
    return names


def _unique_column_sets(engine: Engine, table: str) -> list[tuple[str, ...]]:
    inspector = inspect(engine)
    sets: list[tuple[str, ...]] = []
    try:
        for constraint in inspector.get_unique_constraints(table):
            columns = tuple(constraint.get("column_names") or [])
            if columns:
                sets.append(columns)
    except NotImplementedError:
        pass
    try:
        for index in inspector.get_indexes(table):
            if index.get("unique"):
                columns = tuple(index.get("column_names") or [])
                if columns:
                    sets.append(columns)
    except NotImplementedError:
        pass
    return sets


def _index_names(engine: Engine, table: str) -> set[str]:
    inspector = inspect(engine)
    names: set[str] = set()
    try:
        for index in inspector.get_indexes(table):
            name = index.get("name")
            if name:
                names.add(name)
    except NotImplementedError:
        pass
    return names


def _replace_unique_constraints(engine: Engine) -> None:
    dialect = engine.dialect.name
    if dialect == "sqlite":
        _sqlite_rebuild_if_needed(engine)
        return

    statements = [
        ("words", "uq_words_surface", "uq_words_user_surface", "user_id, surface"),
        ("grammar_points", "uq_grammar_name", "uq_grammar_user_name", "user_id, name"),
        ("app_settings", None, "uq_app_settings_user_id", "user_id"),
    ]
    for table, old_name, new_name, columns in statements:
        if table not in _table_names(engine):
            continue
        existing = _unique_constraint_names(engine, table)
        index_names = _index_names(engine, table)
        with engine.begin() as connection:
            if old_name and old_name in existing:
                connection.execute(text(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {old_name}"))
            if new_name not in existing and new_name not in index_names:
                connection.execute(
                    text(f"CREATE UNIQUE INDEX IF NOT EXISTS {new_name} ON {table} ({columns})")
                )


def _sqlite_rebuild_if_needed(engine: Engine) -> None:
    words_uniques = _unique_column_sets(engine, "words") if "words" in _table_names(engine) else []
    grammar_uniques = (
        _unique_column_sets(engine, "grammar_points") if "grammar_points" in _table_names(engine) else []
    )
    settings_uniques = (
        _unique_column_sets(engine, "app_settings") if "app_settings" in _table_names(engine) else []
    )
    needs_words = ("surface",) in words_uniques or ("user_id", "surface") not in words_uniques
    needs_grammar = ("name",) in grammar_uniques or ("user_id", "name") not in grammar_uniques
    needs_settings = ("user_id",) not in settings_uniques
    if "words" in _table_names(engine) and needs_words:
        _sqlite_rebuild_words(engine)
    if "grammar_points" in _table_names(engine) and needs_grammar:
        _sqlite_rebuild_grammar(engine)
    if "app_settings" in _table_names(engine) and needs_settings:
        _sqlite_rebuild_settings(engine)


def _sqlite_rebuild_words(engine: Engine) -> None:
    with engine.begin() as connection:
        connection.execute(text("PRAGMA foreign_keys=OFF"))
        connection.execute(
            text(
                """
                CREATE TABLE words_new (
                    id INTEGER PRIMARY KEY,
                    user_id VARCHAR(64) NOT NULL DEFAULT 'legacy',
                    surface VARCHAR(120) NOT NULL,
                    reading VARCHAR(120) NOT NULL,
                    meaning VARCHAR(400) NOT NULL,
                    pos VARCHAR(80) NOT NULL,
                    practice_count INTEGER NOT NULL,
                    last_practiced_at TIMESTAMP,
                    created_at TIMESTAMP NOT NULL,
                    updated_at TIMESTAMP NOT NULL,
                    UNIQUE (user_id, surface)
                )
                """
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO words_new (
                    id, user_id, surface, reading, meaning, pos, practice_count,
                    last_practiced_at, created_at, updated_at
                )
                SELECT
                    id,
                    COALESCE(NULLIF(user_id, ''), 'legacy'),
                    surface, reading, meaning, pos, practice_count,
                    last_practiced_at, created_at, updated_at
                FROM words
                """
            )
        )
        connection.execute(text("DROP TABLE words"))
        connection.execute(text("ALTER TABLE words_new RENAME TO words"))
        connection.execute(text("CREATE INDEX IF NOT EXISTS ix_words_surface ON words (surface)"))
        connection.execute(text("CREATE INDEX IF NOT EXISTS ix_words_user_id ON words (user_id)"))
        connection.execute(text("PRAGMA foreign_keys=ON"))


def _sqlite_rebuild_grammar(engine: Engine) -> None:
    with engine.begin() as connection:
        connection.execute(text("PRAGMA foreign_keys=OFF"))
        connection.execute(
            text(
                """
                CREATE TABLE grammar_points_new (
                    id INTEGER PRIMARY KEY,
                    user_id VARCHAR(64) NOT NULL DEFAULT 'legacy',
                    name VARCHAR(160) NOT NULL,
                    pattern VARCHAR(240) NOT NULL,
                    notes TEXT NOT NULL,
                    example TEXT NOT NULL,
                    active BOOLEAN NOT NULL,
                    practice_count INTEGER NOT NULL,
                    last_practiced_at TIMESTAMP,
                    created_at TIMESTAMP NOT NULL,
                    updated_at TIMESTAMP NOT NULL,
                    UNIQUE (user_id, name)
                )
                """
            )
        )
        connection.execute(
            text(
                """
                INSERT INTO grammar_points_new (
                    id, user_id, name, pattern, notes, example, active, practice_count,
                    last_practiced_at, created_at, updated_at
                )
                SELECT
                    id,
                    COALESCE(NULLIF(user_id, ''), 'legacy'),
                    name, pattern, notes, example, active, practice_count,
                    last_practiced_at, created_at, updated_at
                FROM grammar_points
                """
            )
        )
        connection.execute(text("DROP TABLE grammar_points"))
        connection.execute(text("ALTER TABLE grammar_points_new RENAME TO grammar_points"))
        connection.execute(
            text("CREATE INDEX IF NOT EXISTS ix_grammar_points_name ON grammar_points (name)")
        )
        connection.execute(
            text("CREATE INDEX IF NOT EXISTS ix_grammar_points_user_id ON grammar_points (user_id)")
        )
        connection.execute(text("PRAGMA foreign_keys=ON"))


def _sqlite_rebuild_settings(engine: Engine) -> None:
    columns = _columns(engine, "app_settings")
    generation_expr = "generation_mode" if "generation_mode" in columns else "'auto'"
    with engine.begin() as connection:
        connection.execute(text("PRAGMA foreign_keys=OFF"))
        connection.execute(
            text(
                """
                CREATE TABLE app_settings_new (
                    id INTEGER PRIMARY KEY,
                    user_id VARCHAR(64) NOT NULL DEFAULT 'legacy',
                    furigana_default BOOLEAN NOT NULL,
                    politeness_hint_default BOOLEAN NOT NULL,
                    grammar_hint_default BOOLEAN NOT NULL,
                    direction_mode VARCHAR(32) NOT NULL,
                    politeness_style VARCHAR(32) NOT NULL,
                    new_words_min INTEGER NOT NULL,
                    new_words_max INTEGER NOT NULL,
                    llm_model_override VARCHAR(160),
                    last_direction VARCHAR(32),
                    prompt_templates JSON,
                    generation_mode VARCHAR(32) NOT NULL DEFAULT 'auto',
                    updated_at TIMESTAMP NOT NULL,
                    UNIQUE (user_id)
                )
                """
            )
        )
        connection.execute(
            text(
                f"""
                INSERT INTO app_settings_new (
                    id, user_id, furigana_default, politeness_hint_default, grammar_hint_default,
                    direction_mode, politeness_style, new_words_min, new_words_max,
                    llm_model_override, last_direction, prompt_templates, generation_mode, updated_at
                )
                SELECT
                    id,
                    COALESCE(NULLIF(user_id, ''), 'legacy'),
                    furigana_default, politeness_hint_default, grammar_hint_default,
                    direction_mode, politeness_style, new_words_min, new_words_max,
                    llm_model_override, last_direction, prompt_templates, {generation_expr}, updated_at
                FROM app_settings
                """
            )
        )
        connection.execute(text("DROP TABLE app_settings"))
        connection.execute(text("ALTER TABLE app_settings_new RENAME TO app_settings"))
        connection.execute(
            text("CREATE INDEX IF NOT EXISTS ix_app_settings_user_id ON app_settings (user_id)")
        )
        connection.execute(text("PRAGMA foreign_keys=ON"))


def _ensure_user_id_indexes(engine: Engine) -> None:
    for table in USER_TABLES:
        if table not in _table_names(engine):
            continue
        index_name = f"ix_{table}_user_id"
        if index_name in _index_names(engine, table):
            continue
        with engine.begin() as connection:
            connection.execute(text(f"CREATE INDEX IF NOT EXISTS {index_name} ON {table} (user_id)"))
    if "practice_queue" in _table_names(engine):
        if "ix_practice_queue_user_id" not in _index_names(engine, "practice_queue"):
            with engine.begin() as connection:
                connection.execute(
                    text(
                        "CREATE INDEX IF NOT EXISTS ix_practice_queue_user_id "
                        "ON practice_queue (user_id)"
                    )
                )


def _clear_practice_queue_consumed_at(engine: Engine) -> None:
    """One-time restore of previously viewed sentences into the persistent practice pool."""
    if not _needs_consumed_at_clear(engine):
        return
    with engine.begin() as connection:
        connection.execute(
            text("UPDATE practice_queue SET consumed_at = NULL WHERE consumed_at IS NOT NULL")
        )


def _ensure_practice_srs_columns(engine: Engine) -> None:
    if "practice_queue" not in _table_names(engine):
        return
    existing = _columns(engine, "practice_queue")
    dialect = engine.dialect.name
    additions = [
        ("next_review_at", "TIMESTAMP" if dialect == "sqlite" else "TIMESTAMPTZ"),
        ("last_rating", "VARCHAR(16)"),
        ("easy_streak", "INTEGER NOT NULL DEFAULT 0"),
        ("review_count", "INTEGER NOT NULL DEFAULT 0"),
    ]
    for column_name, column_type in additions:
        if column_name in existing:
            continue
        with engine.begin() as connection:
            if dialect == "sqlite":
                connection.execute(
                    text(f"ALTER TABLE practice_queue ADD COLUMN {column_name} {column_type}")
                )
            else:
                connection.execute(
                    text(
                        f"ALTER TABLE practice_queue ADD COLUMN IF NOT EXISTS "
                        f"{column_name} {column_type}"
                    )
                )


def _ensure_review_history_table(engine: Engine) -> None:
    if "review_history" in _table_names(engine):
        return
    dialect = engine.dialect.name
    timestamp = "TIMESTAMP" if dialect == "sqlite" else "TIMESTAMPTZ"
    serial = "INTEGER PRIMARY KEY" if dialect == "sqlite" else "SERIAL PRIMARY KEY"
    fk = (
        "REFERENCES practice_queue(id) ON DELETE SET NULL"
        if "practice_queue" in _table_names(engine)
        else ""
    )
    with engine.begin() as connection:
        connection.execute(
            text(
                f"""
                CREATE TABLE IF NOT EXISTS review_history (
                    id {serial},
                    user_id VARCHAR(64) NOT NULL,
                    queue_item_id INTEGER {fk},
                    rating VARCHAR(16) NOT NULL,
                    direction VARCHAR(32) NOT NULL,
                    politeness VARCHAR(16) NOT NULL,
                    grammar_name VARCHAR(160),
                    reviewed_at {timestamp} NOT NULL
                )
                """
            )
        )
        connection.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_review_history_user_id "
                "ON review_history (user_id)"
            )
        )
        connection.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_review_history_queue_item_id "
                "ON review_history (queue_item_id)"
            )
        )
        connection.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_review_history_reviewed_at "
                "ON review_history (reviewed_at)"
            )
        )

