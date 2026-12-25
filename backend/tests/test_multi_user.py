from datetime import datetime, timezone

from sqlalchemy import create_engine, inspect, text

from app.auth import reset_jwks_cache
from app.config import get_settings
from app.database import configure_database, get_session_factory, init_db
from app.models import AppSettings, GrammarPoint, PracticeQueueItem, UserApiToken, Word


USER_A = {"Authorization": "Bearer jwt-user-a"}
USER_B = {"Authorization": "Bearer jwt-user-b"}

SAMPLE_ITEM = {
    "direction": "jp_to_en",
    "japanese": "今、友達と音楽を聞いています。",
    "english": "Right now I am listening to music with a friend.",
    "politeness": "polite",
    "new_words": [
        {
            "surface": "今",
            "reading": "いま",
            "meaning": "now",
            "part_of_speech": "Noun",
            "dict_form": "今",
            "dict_reading": "いま",
        },
        {
            "surface": "友達",
            "reading": "ともだち",
            "meaning": "friend",
            "part_of_speech": "Noun",
            "dict_form": "友達",
            "dict_reading": "ともだち",
        },
        {
            "surface": "音楽",
            "reading": "おんがく",
            "meaning": "music",
            "part_of_speech": "Noun",
            "dict_form": "音楽",
            "dict_reading": "おんがく",
        },
        {
            "surface": "聞いています",
            "reading": "きいています",
            "meaning": "to listen",
            "part_of_speech": "Verb",
            "dict_form": "聞く",
            "dict_reading": "きく",
        },
    ],
}


def _enable_mocked_auth(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("NEON_AUTH_BASE_URL", "https://example.test/neondb/auth")
    monkeypatch.setenv("NEON_AUTH_JWKS_URL", "https://example.test/jwks.json")
    get_settings.cache_clear()
    reset_jwks_cache()

    def fake_verify(token: str) -> dict:
        mapping = {
            "jwt-user-a": {"sub": "user-a", "email": "a@example.com", "name": "User A"},
            "jwt-user-b": {"sub": "user-b", "email": "b@example.com", "name": "User B"},
        }
        payload = mapping.get(token)
        if payload is None:
            from fastapi import HTTPException

            raise HTTPException(status_code=401, detail="Invalid or missing credentials")
        return payload

    monkeypatch.setattr("app.auth.verify_neon_jwt", fake_verify)


def test_users_are_isolated_across_words_grammar_settings_and_queue(client, monkeypatch):
    _enable_mocked_auth(monkeypatch)

    created_a = client.post(
        "/api/words",
        json={"surface": "聞く", "reading": "きく", "meaning": "listen", "pos": "Verb"},
        headers=USER_A,
    )
    created_b = client.post(
        "/api/words",
        json={"surface": "聞く", "reading": "きく", "meaning": "ask", "pos": "Verb"},
        headers=USER_B,
    )
    assert created_a.status_code == 200
    assert created_b.status_code == 200
    word_a = created_a.json()["added"][0]
    word_b = created_b.json()["added"][0]
    assert word_a["id"] != word_b["id"]

    grammar_a = client.post(
        "/api/grammar",
        json={"name": "because (から)", "pattern": "から"},
        headers=USER_A,
    )
    grammar_b = client.post(
        "/api/grammar",
        json={"name": "because (から)", "pattern": "ので"},
        headers=USER_B,
    )
    assert grammar_a.status_code == 200
    assert grammar_b.status_code == 200

    client.put("/api/settings", json={"direction_mode": "en_to_jp"}, headers=USER_A)
    client.put("/api/settings", json={"direction_mode": "jp_to_en", "generation_mode": "queue_only"}, headers=USER_B)

    queued = client.post("/api/practice/queue", json={"items": [SAMPLE_ITEM]}, headers=USER_A)
    assert queued.status_code == 200
    assert queued.json()["queue_count"] == 1

    words_a = client.get("/api/words", headers=USER_A).json()
    words_b = client.get("/api/words", headers=USER_B).json()
    assert [word["meaning"] for word in words_a] == ["listen"]
    assert [word["meaning"] for word in words_b] == ["ask"]

    grammar_list_a = client.get("/api/grammar", headers=USER_A).json()
    grammar_list_b = client.get("/api/grammar", headers=USER_B).json()
    assert grammar_list_a[0]["pattern"] == "から"
    assert grammar_list_b[0]["pattern"] == "ので"

    settings_a = client.get("/api/settings", headers=USER_A).json()
    settings_b = client.get("/api/settings", headers=USER_B).json()
    assert settings_a["direction_mode"] == "en_to_jp"
    assert settings_b["direction_mode"] == "jp_to_en"
    assert settings_a["queue_count"] == 1
    assert settings_b["queue_count"] == 0

    assert client.get("/api/practice/queue", headers=USER_B).json()["queue_count"] == 0
    stolen = client.patch(f"/api/words/{word_a['id']}", json={"meaning": "stolen"}, headers=USER_B)
    assert stolen.status_code == 404
    deleted = client.delete(f"/api/grammar/{grammar_a.json()['id']}", headers=USER_B)
    assert deleted.status_code == 404
    queue_id = client.get("/api/practice/queue", headers=USER_A).json()["items"][0]["id"]
    stolen_queue = client.delete(f"/api/practice/queue/{queue_id}", headers=USER_B)
    assert stolen_queue.status_code == 404
    assert client.get("/api/practice/queue", headers=USER_A).json()["queue_count"] == 1

    context_b = client.get("/api/agent/context", headers=USER_B).json()
    assert [item["term"] for item in context_b["vocabulary"]] == ["聞く"]
    assert context_b["vocabulary"][0]["meaning"] == "ask"
    assert context_b["queue_count"] == 0


def test_missing_and_invalid_credentials_are_rejected(client, monkeypatch):
    _enable_mocked_auth(monkeypatch)
    assert client.get("/api/words").status_code == 401
    assert client.get("/api/words", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert client.get("/api/health").status_code == 200


def test_personal_token_lifecycle_and_revocation(client, monkeypatch):
    _enable_mocked_auth(monkeypatch)

    created = client.post("/api/tokens", json={"name": "Grok Bot"}, headers=USER_A)
    assert created.status_code == 200
    body = created.json()
    raw = body["token"]
    assert raw.startswith("sensei_")
    assert body["name"] == "Grok Bot"
    assert body["token_prefix"] == raw[:12]
    assert "token_hash" not in body

    listed = client.get("/api/tokens", headers=USER_A)
    assert listed.status_code == 200
    tokens = listed.json()
    assert len(tokens) == 1
    assert tokens[0]["token_prefix"] == raw[:12]
    assert "token" not in tokens[0]
    assert tokens[0]["last_used_at"] is None

    other_user_list = client.get("/api/tokens", headers=USER_B)
    assert other_user_list.json() == []

    bearer = client.get("/api/agent/context", headers={"Authorization": f"Bearer {raw}"})
    assert bearer.status_code == 200
    header = client.post(
        "/api/agent/words",
        json={"words": [{"term": "天気", "reading": "てんき", "meaning": "weather", "part_of_speech": "Noun"}]},
        headers={"X-API-Key": raw},
    )
    assert header.status_code == 200

    after_use = client.get("/api/tokens", headers=USER_A).json()[0]
    assert after_use["last_used_at"] is not None

    session_only = client.get("/api/tokens", headers={"Authorization": f"Bearer {raw}"})
    assert session_only.status_code == 401

    db = get_session_factory()()
    try:
        row = db.get(UserApiToken, body["id"])
        assert row is not None
        assert row.last_used_at is not None
        assert row.token_hash != raw
    finally:
        db.close()

    revoked = client.delete(f"/api/tokens/{body['id']}", headers=USER_A)
    assert revoked.status_code == 200
    assert client.get("/api/tokens", headers=USER_A).json() == []
    assert client.get("/api/agent/context", headers={"Authorization": f"Bearer {raw}"}).status_code == 401
    assert client.get("/api/practice/queue", headers={"X-API-Key": raw}).status_code == 401

    stolen_revoke = client.post("/api/tokens", json={"name": "Other"}, headers=USER_B)
    token_id = stolen_revoke.json()["id"]
    assert client.delete(f"/api/tokens/{token_id}", headers=USER_A).status_code == 404


def test_legacy_rows_are_claimed_by_first_signed_in_user(client, monkeypatch):
    db = get_session_factory()()
    now = datetime.now(timezone.utc)
    try:
        db.add(
            Word(
                user_id="legacy",
                surface="本",
                reading="ほん",
                meaning="book",
                pos="Noun",
                created_at=now,
                updated_at=now,
            )
        )
        db.add(
            GrammarPoint(
                user_id="legacy",
                name="Progressive て-form",
                pattern="〜ている",
                notes="",
                example="",
                active=True,
                created_at=now,
                updated_at=now,
            )
        )
        db.add(
            AppSettings(
                user_id="legacy",
                direction_mode="en_to_jp",
                updated_at=now,
            )
        )
        db.add(
            PracticeQueueItem(
                user_id="legacy",
                direction="jp_to_en",
                japanese="本を読みます。",
                english="I read a book.",
                politeness="polite",
                tokens=[],
                known_word_ids=[],
                known_word_terms=[],
                new_words=[],
                created_at=now,
            )
        )
        db.commit()
    finally:
        db.close()

    _enable_mocked_auth(monkeypatch)
    words = client.get("/api/words", headers=USER_A).json()
    assert [word["surface"] for word in words] == ["本"]
    assert client.get("/api/grammar", headers=USER_A).json()[0]["name"] == "Progressive て-form"
    assert client.get("/api/settings", headers=USER_A).json()["direction_mode"] == "en_to_jp"
    assert client.get("/api/practice/queue", headers=USER_A).json()["queue_count"] == 1

    assert client.get("/api/words", headers=USER_B).json() == []
    assert client.get("/api/grammar", headers=USER_B).json() == []
    assert client.get("/api/practice/queue", headers=USER_B).json()["queue_count"] == 0


def test_idempotent_migration_on_existing_v1_schema(tmp_path, monkeypatch):
    db_path = tmp_path / "legacy.db"
    engine = create_engine(f"sqlite:///{db_path}")
    now = datetime.now(timezone.utc).isoformat()
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                CREATE TABLE words (
                    id INTEGER PRIMARY KEY,
                    surface VARCHAR(120) NOT NULL UNIQUE,
                    reading VARCHAR(120) NOT NULL,
                    meaning VARCHAR(400) NOT NULL,
                    pos VARCHAR(80) NOT NULL,
                    practice_count INTEGER NOT NULL,
                    last_practiced_at TIMESTAMP,
                    created_at TIMESTAMP NOT NULL,
                    updated_at TIMESTAMP NOT NULL
                )
                """
            )
        )
        connection.execute(
            text(
                """
                CREATE TABLE grammar_points (
                    id INTEGER PRIMARY KEY,
                    name VARCHAR(160) NOT NULL UNIQUE,
                    pattern VARCHAR(240) NOT NULL,
                    notes TEXT NOT NULL,
                    example TEXT NOT NULL,
                    active BOOLEAN NOT NULL,
                    practice_count INTEGER NOT NULL,
                    last_practiced_at TIMESTAMP,
                    created_at TIMESTAMP NOT NULL,
                    updated_at TIMESTAMP NOT NULL
                )
                """
            )
        )
        connection.execute(
            text(
                """
                CREATE TABLE app_settings (
                    id INTEGER PRIMARY KEY,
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
                    updated_at TIMESTAMP NOT NULL
                )
                """
            )
        )
        connection.execute(
            text(
                """
                CREATE TABLE practice_queue (
                    id INTEGER PRIMARY KEY,
                    direction VARCHAR(32) NOT NULL,
                    japanese TEXT NOT NULL,
                    english TEXT NOT NULL,
                    politeness VARCHAR(16) NOT NULL,
                    tokens JSON NOT NULL,
                    grammar_name VARCHAR(160),
                    grammar_pattern VARCHAR(240),
                    known_word_ids JSON NOT NULL,
                    known_word_terms JSON NOT NULL,
                    new_words JSON NOT NULL,
                    notes TEXT,
                    created_at TIMESTAMP NOT NULL,
                    consumed_at TIMESTAMP
                )
                """
            )
        )
        connection.execute(
            text(
                "INSERT INTO words (surface, reading, meaning, pos, practice_count, created_at, updated_at) "
                "VALUES ('聞く', 'きく', 'listen', 'Verb', 0, :now, :now)"
            ),
            {"now": now},
        )
        connection.execute(
            text(
                "INSERT INTO grammar_points (name, pattern, notes, example, active, practice_count, created_at, updated_at) "
                "VALUES ('から', 'から', '', '', 1, 0, :now, :now)"
            ),
            {"now": now},
        )
        connection.execute(
            text(
                "INSERT INTO app_settings (id, furigana_default, politeness_hint_default, grammar_hint_default, "
                "direction_mode, politeness_style, new_words_min, new_words_max, generation_mode, updated_at) "
                "VALUES (1, 1, 1, 0, 'alternating', 'mixed', 1, 2, 'auto', :now)"
            ),
            {"now": now},
        )
        connection.execute(
            text(
                "INSERT INTO practice_queue (direction, japanese, english, politeness, tokens, known_word_ids, "
                "known_word_terms, new_words, created_at) "
                "VALUES ('jp_to_en', '聞きます。', 'I listen.', 'polite', '[]', '[]', '[]', '[]', :now)"
            ),
            {"now": now},
        )

    db_url = f"sqlite:///{db_path}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.delenv("NEON_AUTH_JWKS_URL", raising=False)
    monkeypatch.delenv("NEON_AUTH_BASE_URL", raising=False)
    get_settings.cache_clear()
    configure_database(db_url)
    init_db()
    init_db()

    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    assert "user_api_tokens" in tables
    for table in ("words", "grammar_points", "practice_queue", "app_settings"):
        columns = {column["name"] for column in inspector.get_columns(table)}
        assert "user_id" in columns

    with engine.begin() as connection:
        assert connection.execute(text("SELECT prompt_templates FROM app_settings")).one() == (None,)
        word_user = connection.execute(text("SELECT user_id, surface FROM words")).one()
        assert word_user[0] == "legacy"
        assert word_user[1] == "聞く"
        connection.execute(
            text(
                "INSERT INTO words (user_id, surface, reading, meaning, pos, practice_count, created_at, updated_at) "
                "VALUES ('user-a', '聞く', 'きく', 'listen', 'Verb', 0, :now, :now)"
            ),
            {"now": now},
        )
        connection.execute(
            text(
                "INSERT INTO words (user_id, surface, reading, meaning, pos, practice_count, created_at, updated_at) "
                "VALUES ('user-b', '聞く', 'きく', 'ask', 'Verb', 0, :now, :now)"
            ),
            {"now": now},
        )
        count = connection.execute(text("SELECT COUNT(*) FROM words WHERE surface = '聞く'")).scalar()
        assert count == 3

    get_settings.cache_clear()


def test_prompt_templates_are_personal_and_session_managed(client, monkeypatch):
    _enable_mocked_auth(monkeypatch)
    templates = {"instructions": "Use {{base_url}} with {{token}}"}
    url = "/api/settings"
    client.put(url, json={"prompt_templates": templates}, headers=USER_A)
    assert client.get(url, headers=USER_B).json()["prompt_templates"] == {}
    token = client.post("/api/tokens", json={"name": "Agent"}, headers=USER_A).json()["token"]
    response = client.put(url, json={"prompt_templates": {}}, headers={"X-API-Key": token})
    assert response.status_code == 403
    assert client.get(url, headers=USER_A).json()["prompt_templates"] == templates
