from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

from sqlalchemy import inspect, text

from app.config import get_settings
from app.database import configure_database, get_engine, init_db
from app.migrate import (
    _backfill_user_ids,
    _clear_practice_queue_consumed_at,
    _migrate_schema_unlocked,
    _postgres_schema_needs_work,
    _schema_needs_work,
    _user_id_needs_default,
    _user_id_needs_not_null,
    ensure_schema,
    migrate_schema,
)


def _disable_auth_env(monkeypatch) -> None:
    monkeypatch.delenv("NEON_AUTH_JWKS_URL", raising=False)
    monkeypatch.delenv("NEON_AUTH_BASE_URL", raising=False)
    monkeypatch.delenv("SENSEI_API_TOKEN", raising=False)
    get_settings.cache_clear()


def test_source_never_uses_session_advisory_locks() -> None:
    migrate_source = Path(__file__).resolve().parents[1] / "app" / "migrate.py"
    database_source = Path(__file__).resolve().parents[1] / "app" / "database.py"
    combined = migrate_source.read_text() + database_source.read_text()
    # Ban the session-level lock SQL; comments may mention the name for clarity.
    assert "SELECT pg_advisory_lock" not in combined
    assert "pg_advisory_unlock" not in combined
    assert "pg_advisory_xact_lock" in migrate_source.read_text()


def test_second_init_db_issues_no_ddl(tmp_path, monkeypatch):
    from sqlalchemy import event

    db_url = f"sqlite:///{tmp_path / 'sensei.db'}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    _disable_auth_env(monkeypatch)
    configure_database(db_url)
    init_db()

    engine = get_engine()
    ddl_statements: list[str] = []

    def before_cursor_execute(  # type: ignore[no-untyped-def]
        _conn, _cursor, statement, _parameters, _context, _executemany
    ) -> None:
        sql = str(statement).strip().upper()
        if sql.startswith(("ALTER ", "CREATE ", "DROP ", "UPDATE ")):
            ddl_statements.append(sql)

    event.listen(engine, "before_cursor_execute", before_cursor_execute)
    try:
        init_db()
    finally:
        event.remove(engine, "before_cursor_execute", before_cursor_execute)

    assert ddl_statements == []
    assert _schema_needs_work(engine) is False


def test_already_migrated_schema_uses_zero_locks_and_zero_ddl(tmp_path, monkeypatch):
    from sqlalchemy import event

    db_url = f"sqlite:///{tmp_path / 'ready.db'}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    _disable_auth_env(monkeypatch)
    configure_database(db_url)
    init_db()

    engine = get_engine()
    statements: list[str] = []

    def before_cursor_execute(  # type: ignore[no-untyped-def]
        _conn, _cursor, statement, _parameters, _context, _executemany
    ) -> None:
        statements.append(str(statement))

    event.listen(engine, "before_cursor_execute", before_cursor_execute)
    try:
        ensure_schema(engine)
        migrate_schema(engine)
    finally:
        event.remove(engine, "before_cursor_execute", before_cursor_execute)

    joined = "\n".join(statements).lower()
    assert "pg_advisory" not in joined
    assert not any(
        sql.strip().upper().startswith(("ALTER ", "CREATE ", "DROP ", "UPDATE "))
        for sql in statements
    )


def test_postgres_schema_needs_work_uses_single_query_on_one_connection() -> None:
    """Cold-start fast path must not open dozens of NullPool TLS connections."""
    connect_count = {"n": 0}
    execute_count = {"n": 0}
    connection = MagicMock()

    def fake_execute(statement, *args, **kwargs):  # type: ignore[no-untyped-def]
        execute_count["n"] += 1
        sql = str(statement)
        assert "information_schema" in sql.lower() or "pg_indexes" in sql.lower()
        assert "needs_work" in sql.lower()
        result = MagicMock()
        result.scalar_one.return_value = False
        return result

    connection.execute.side_effect = fake_execute

    @contextmanager
    def fake_connect():
        connect_count["n"] += 1
        yield connection

    engine = SimpleNamespace(
        dialect=SimpleNamespace(name="postgresql"),
        connect=fake_connect,
    )

    assert _schema_needs_work(engine) is False  # type: ignore[arg-type]
    assert connect_count["n"] == 1
    assert execute_count["n"] == 1
    assert connection.execute.call_count == 1


def test_postgres_schema_needs_work_treats_missing_relations_as_needs_work() -> None:
    from sqlalchemy.exc import ProgrammingError

    connection = MagicMock()
    connection.execute.side_effect = ProgrammingError(
        "SELECT …",
        {},
        Exception("relation \"words\" does not exist"),
    )

    @contextmanager
    def fake_connect():
        yield connection

    engine = SimpleNamespace(
        dialect=SimpleNamespace(name="postgresql"),
        connect=fake_connect,
    )

    assert _postgres_schema_needs_work(engine) is True  # type: ignore[arg-type]
    assert connection.execute.call_count == 1


def test_consumed_at_clear_is_skipped_when_already_null(tmp_path, monkeypatch):
    db_url = f"sqlite:///{tmp_path / 'queue.db'}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    _disable_auth_env(monkeypatch)
    configure_database(db_url)
    init_db()

    engine = get_engine()
    now = datetime.now(timezone.utc).isoformat()
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO practice_queue ("
                "user_id, direction, japanese, english, politeness, tokens, "
                "known_word_ids, known_word_terms, new_words, created_at, consumed_at"
                ") VALUES ("
                "'legacy', 'jp_to_en', 'はい。', 'Yes.', 'plain', '[]', '[]', '[]', '[]', :now, NULL"
                ")"
            ),
            {"now": now},
        )

    updates: list[str] = []
    real_begin = engine.begin

    @contextmanager
    def tracking_begin():
        with real_begin() as connection:
            original = connection.execute

            def execute(statement, *args, **kwargs):  # type: ignore[no-untyped-def]
                sql = str(statement)
                if "UPDATE practice_queue SET consumed_at" in sql:
                    updates.append(sql)
                return original(statement, *args, **kwargs)

            connection.execute = execute  # type: ignore[method-assign]
            yield connection

    monkeypatch.setattr(engine, "begin", tracking_begin)
    _clear_practice_queue_consumed_at(engine)
    assert updates == []


def test_consumed_at_clear_runs_once_when_needed(tmp_path, monkeypatch):
    db_url = f"sqlite:///{tmp_path / 'queue-clear.db'}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    _disable_auth_env(monkeypatch)
    configure_database(db_url)
    init_db()

    engine = get_engine()
    now = datetime.now(timezone.utc).isoformat()
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO practice_queue ("
                "user_id, direction, japanese, english, politeness, tokens, "
                "known_word_ids, known_word_terms, new_words, created_at, consumed_at"
                ") VALUES ("
                "'legacy', 'jp_to_en', 'はい。', 'Yes.', 'plain', '[]', '[]', '[]', '[]', :now, :now"
                ")"
            ),
            {"now": now},
        )

    _clear_practice_queue_consumed_at(engine)
    with engine.connect() as connection:
        remaining = connection.execute(
            text("SELECT COUNT(*) FROM practice_queue WHERE consumed_at IS NOT NULL")
        ).scalar()
    assert remaining == 0

    updates: list[str] = []
    real_begin = engine.begin

    @contextmanager
    def tracking_begin():
        with real_begin() as connection:
            original = connection.execute

            def execute(statement, *args, **kwargs):  # type: ignore[no-untyped-def]
                sql = str(statement)
                if "UPDATE practice_queue SET consumed_at" in sql:
                    updates.append(sql)
                return original(statement, *args, **kwargs)

            connection.execute = execute  # type: ignore[method-assign]
            yield connection

    monkeypatch.setattr(engine, "begin", tracking_begin)
    _clear_practice_queue_consumed_at(engine)
    assert updates == []


def test_postgres_backfill_skips_alter_when_schema_ready(monkeypatch):
    begins: list[str] = []

    @contextmanager
    def fake_begin():
        begins.append("begin")
        yield MagicMock()

    engine = SimpleNamespace(dialect=SimpleNamespace(name="postgresql"), begin=fake_begin)

    monkeypatch.setattr("app.migrate._table_names", lambda _engine: {"words"})
    monkeypatch.setattr("app.migrate._columns", lambda _engine, _table: {"user_id"})
    monkeypatch.setattr("app.migrate._needs_null_user_id_backfill", lambda _engine, _table: False)
    monkeypatch.setattr("app.migrate._user_id_needs_not_null", lambda _engine, _table: False)
    monkeypatch.setattr("app.migrate._user_id_needs_default", lambda _engine, _table: False)

    _backfill_user_ids(engine)  # type: ignore[arg-type]
    assert begins == []


def test_postgres_backfill_alters_only_when_nullable(monkeypatch):
    executed: list[str] = []

    connection = MagicMock()

    def fake_execute(statement, *args, **kwargs):  # type: ignore[no-untyped-def]
        executed.append(str(statement))
        return MagicMock()

    connection.execute.side_effect = fake_execute

    @contextmanager
    def fake_begin():
        yield connection

    engine = SimpleNamespace(dialect=SimpleNamespace(name="postgresql"), begin=fake_begin)

    monkeypatch.setattr("app.migrate.USER_TABLES", ("words",))
    monkeypatch.setattr("app.migrate._table_names", lambda _engine: {"words"})
    monkeypatch.setattr("app.migrate._columns", lambda _engine, _table: {"user_id"})
    monkeypatch.setattr("app.migrate._needs_null_user_id_backfill", lambda _engine, _table: False)
    monkeypatch.setattr("app.migrate._user_id_needs_not_null", lambda _engine, _table: True)
    monkeypatch.setattr("app.migrate._user_id_needs_default", lambda _engine, _table: False)

    _backfill_user_ids(engine)  # type: ignore[arg-type]
    assert any("ALTER COLUMN user_id SET NOT NULL" in sql for sql in executed)
    assert not any("SET DEFAULT" in sql for sql in executed)


def test_user_id_nullability_helpers_on_sqlite(tmp_path, monkeypatch):
    db_url = f"sqlite:///{tmp_path / 'helpers.db'}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    _disable_auth_env(monkeypatch)
    configure_database(db_url)
    init_db()

    engine = get_engine()
    assert _user_id_needs_not_null(engine, "words") is False
    assert _user_id_needs_default(engine, "words") is False


def test_ensure_schema_postgres_uses_xact_lock_inside_transaction(monkeypatch):
    executed: list[str] = []
    connection = MagicMock()
    begin_entered = {"count": 0}

    def fake_execute(statement, *args, **kwargs):  # type: ignore[no-untyped-def]
        executed.append(str(statement))
        return MagicMock()

    connection.execute.side_effect = fake_execute

    @contextmanager
    def fake_begin():
        begin_entered["count"] += 1
        yield connection

    engine = SimpleNamespace(
        dialect=SimpleNamespace(name="postgresql"),
        begin=fake_begin,
    )

    create_all = MagicMock()
    monkeypatch.setattr("app.database.Base.metadata.create_all", create_all)
    migrate = MagicMock()
    monkeypatch.setattr("app.migrate._migrate_schema_unlocked", migrate)

    # First check returns True; re-check inside the locked transaction also True.
    calls = {"n": 0}

    def needs_work(_engine) -> bool:
        calls["n"] += 1
        return True

    monkeypatch.setattr("app.migrate._schema_needs_work", needs_work)

    ensure_schema(engine)  # type: ignore[arg-type]

    assert begin_entered["count"] == 1
    assert any("pg_advisory_xact_lock" in sql for sql in executed)
    assert not any("pg_advisory_unlock" in sql for sql in executed)
    assert all("pg_advisory_lock(" not in sql for sql in executed)
    create_all.assert_called_once()
    migrate.assert_called_once()
    assert calls["n"] >= 2  # pre-check + re-check after lock


def test_ensure_schema_postgres_skips_work_after_lock_if_peer_finished(monkeypatch):
    executed: list[str] = []
    connection = MagicMock()

    def fake_execute(statement, *args, **kwargs):  # type: ignore[no-untyped-def]
        executed.append(str(statement))
        return MagicMock()

    connection.execute.side_effect = fake_execute

    @contextmanager
    def fake_begin():
        yield connection

    engine = SimpleNamespace(
        dialect=SimpleNamespace(name="postgresql"),
        begin=fake_begin,
    )

    checks = {"n": 0}

    def needs_work(_engine) -> bool:
        checks["n"] += 1
        # First cold-start check: work needed. After lock: peer already migrated.
        return checks["n"] == 1

    monkeypatch.setattr("app.migrate._schema_needs_work", needs_work)
    create_all = MagicMock()
    monkeypatch.setattr("app.database.Base.metadata.create_all", create_all)
    migrate = MagicMock()
    monkeypatch.setattr("app.migrate._migrate_schema_unlocked", migrate)

    ensure_schema(engine)  # type: ignore[arg-type]

    assert any("pg_advisory_xact_lock" in sql for sql in executed)
    create_all.assert_not_called()
    migrate.assert_not_called()


def test_ensure_schema_idempotent(tmp_path, monkeypatch):
    db_url = f"sqlite:///{tmp_path / 'ensure.db'}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    _disable_auth_env(monkeypatch)
    configure_database(db_url)
    engine = get_engine()

    ensure_schema(engine)
    ensure_schema(engine)
    migrate_schema(engine)
    _migrate_schema_unlocked(engine)

    tables = set(inspect(engine).get_table_names())
    assert "words" in tables
    assert "user_api_tokens" in tables
    assert "review_history" in tables
    columns = {column["name"] for column in inspect(engine).get_columns("words")}
    assert "user_id" in columns
    practice_columns = {column["name"] for column in inspect(engine).get_columns("practice_queue")}
    assert {"next_review_at", "last_rating", "easy_streak", "review_count"}.issubset(practice_columns)
    assert _schema_needs_work(engine) is False
