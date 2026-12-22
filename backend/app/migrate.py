from __future__ import annotations

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from app.models import LEGACY_USER_ID

USER_TABLES = ("words", "grammar_points", "practice_queue", "app_settings")


def migrate_schema(engine: Engine) -> None:
    """Idempotently upgrade v1 tables to the multi-user schema."""
    _ensure_generation_mode_column(engine)
    _ensure_user_id_columns(engine)
    _backfill_user_ids(engine)
    _ensure_user_api_tokens_table(engine)
    _replace_unique_constraints(engine)
    _ensure_user_id_indexes(engine)
    _clear_practice_queue_consumed_at(engine)


def _table_names(engine: Engine) -> set[str]:
    return set(inspect(engine).get_table_names())


def _columns(engine: Engine, table: str) -> set[str]:
    inspector = inspect(engine)
    if table not in inspector.get_table_names():
        return set()
    return {column["name"] for column in inspector.get_columns(table)}


def _ensure_generation_mode_column(engine: Engine) -> None:
    if "app_settings" not in _table_names(engine):
        return
    if "generation_mode" in _columns(engine, "app_settings"):
        return
    with engine.begin() as connection:
        connection.execute(
            text(
                "ALTER TABLE app_settings ADD COLUMN generation_mode VARCHAR(32) "
                "DEFAULT 'auto' NOT NULL"
            )
        )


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


def _backfill_user_ids(engine: Engine) -> None:
    dialect = engine.dialect.name
    for table in USER_TABLES:
        if table not in _table_names(engine) or "user_id" not in _columns(engine, table):
            continue
        with engine.begin() as connection:
            connection.execute(
                text(
                    f"UPDATE {table} SET user_id = :legacy "
                    "WHERE user_id IS NULL OR user_id = ''"
                ),
                {"legacy": LEGACY_USER_ID},
            )
            if dialect != "sqlite":
                connection.execute(text(f"ALTER TABLE {table} ALTER COLUMN user_id SET NOT NULL"))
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
    with engine.begin() as connection:
        for table, old_name, new_name, columns in statements:
            if table not in _table_names(engine):
                continue
            if old_name:
                connection.execute(text(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {old_name}"))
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
                    llm_model_override, last_direction, generation_mode, updated_at
                )
                SELECT
                    id,
                    COALESCE(NULLIF(user_id, ''), 'legacy'),
                    furigana_default, politeness_hint_default, grammar_hint_default,
                    direction_mode, politeness_style, new_words_min, new_words_max,
                    llm_model_override, last_direction, {generation_expr}, updated_at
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
    with engine.begin() as connection:
        for table in USER_TABLES:
            if table not in _table_names(engine):
                continue
            connection.execute(
                text(f"CREATE INDEX IF NOT EXISTS ix_{table}_user_id ON {table} (user_id)")
            )
        if "practice_queue" in _table_names(engine):
            connection.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_practice_queue_user_id "
                    "ON practice_queue (user_id)"
                )
            )


def _clear_practice_queue_consumed_at(engine: Engine) -> None:
    """Restore previously viewed sentences into the persistent practice pool."""
    if "practice_queue" not in _table_names(engine):
        return
    if "consumed_at" not in _columns(engine, "practice_queue"):
        return
    with engine.begin() as connection:
        connection.execute(
            text("UPDATE practice_queue SET consumed_at = NULL WHERE consumed_at IS NOT NULL")
        )
