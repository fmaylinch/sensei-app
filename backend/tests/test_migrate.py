from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

from sqlalchemy import inspect, text

from app.config import get_settings
from app.database import configure_database, get_engine, init_db
from app.migrate import (
    _backfill_user_ids,
    _clear_practice_queue_consumed_at,
    _migrate_schema_unlocked,
    _user_id_needs_default,
    _user_id_needs_not_null,
    ensure_schema,
    migration_lock,
    migrate_schema,
)


def _disable_auth_env(monkeypatch) -> None:
    monkeypatch.delenv("NEON_AUTH_JWKS_URL", raising=False)
    monkeypatch.delenv("NEON_AUTH_BASE_URL", raising=False)
    monkeypatch.delenv("SENSEI_API_TOKEN", raising=False)
    get_settings.cache_clear()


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


def test_migration_lock_is_noop_for_sqlite(tmp_path, monkeypatch):
    db_url = f"sqlite:///{tmp_path / 'lock.db'}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    _disable_auth_env(monkeypatch)
    configure_database(db_url)
    engine = get_engine()

    with migration_lock(engine):
        pass


def test_migration_lock_uses_postgres_advisory_lock(monkeypatch):
    executed: list[str] = []
    connection = MagicMock()

    def fake_execute(statement, *args, **kwargs):  # type: ignore[no-untyped-def]
        executed.append(str(statement))
        return MagicMock()

    connection.execute.side_effect = fake_execute
    connection.commit = MagicMock()

    @contextmanager
    def fake_connect():
        yield connection

    engine = SimpleNamespace(
        dialect=SimpleNamespace(name="postgresql"),
        connect=fake_connect,
    )

    with migration_lock(engine):  # type: ignore[arg-type]
        executed.append("inside")

    assert any("pg_advisory_lock" in sql for sql in executed)
    assert any("pg_advisory_unlock" in sql for sql in executed)
    assert "inside" in executed
    assert connection.commit.call_count >= 2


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
    columns = {column["name"] for column in inspect(engine).get_columns("words")}
    assert "user_id" in columns
