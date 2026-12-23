from app.config import get_settings
from app.llm import LangChainLLMClient, set_llm_client_factory


SAMPLE_ITEM = {
    "direction": "jp_to_en",
    "japanese": "今、友達と音楽を聞いています。",
    "english": "Right now I am listening to music with a friend.",
    "politeness": "polite",
    "tokens": [
        {"surface": "今", "reading": "いま", "is_new": True, "meaning": "now", "pos": "Noun", "dict_form": "今", "dict_reading": "いま"},
        {"surface": "、"},
        {"surface": "友達", "reading": "ともだち", "is_new": True, "meaning": "friend", "pos": "Noun", "dict_form": "友達", "dict_reading": "ともだち"},
        {"surface": "と"},
        {"surface": "音楽", "reading": "おんがく", "is_new": True, "meaning": "music", "pos": "Noun", "dict_form": "音楽", "dict_reading": "おんがく"},
        {"surface": "を"},
        {
            "surface": "聞いています",
            "reading": "きいています",
            "is_new": True,
            "meaning": "to listen",
            "pos": "Verb",
            "dict_form": "聞く",
            "dict_reading": "きく",
        },
        {"surface": "。"},
    ],
    "grammar_name": "Progressive て-form",
    "grammar_pattern": "〜ています",
    "known_word_terms": ["友達", "聞く"],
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
    "notes": "Queued practice sentence",
}


HOT_TODAY = {
    **SAMPLE_ITEM,
    "japanese": "今日は暑いです。",
    "english": "It is hot today.",
    "tokens": [
        {"surface": "今日", "reading": "きょう", "is_new": True, "meaning": "today", "pos": "Noun", "dict_form": "今日", "dict_reading": "きょう"},
        {"surface": "は"},
        {"surface": "暑い", "reading": "あつい", "is_new": True, "meaning": "hot", "pos": "i-Adj", "dict_form": "暑い", "dict_reading": "あつい"},
        {"surface": "です"},
        {"surface": "。"},
    ],
    "known_word_terms": [],
    "new_words": [
        {
            "surface": "今日",
            "reading": "きょう",
            "meaning": "today",
            "part_of_speech": "Noun",
            "dict_form": "今日",
            "dict_reading": "きょう",
        },
        {
            "surface": "暑い",
            "reading": "あつい",
            "meaning": "hot",
            "part_of_speech": "i-Adj",
            "dict_form": "暑い",
            "dict_reading": "あつい",
        },
    ],
}


COLD_TOMORROW = {
    **SAMPLE_ITEM,
    "japanese": "明日は寒いです。",
    "english": "It will be cold tomorrow.",
    "tokens": [
        {"surface": "明日", "reading": "あした", "is_new": True, "meaning": "tomorrow", "pos": "Noun", "dict_form": "明日", "dict_reading": "あした"},
        {"surface": "は"},
        {"surface": "寒い", "reading": "さむい", "is_new": True, "meaning": "cold", "pos": "i-Adj", "dict_form": "寒い", "dict_reading": "さむい"},
        {"surface": "です"},
        {"surface": "。"},
    ],
    "known_word_terms": [],
    "new_words": [
        {
            "surface": "明日",
            "reading": "あした",
            "meaning": "tomorrow",
            "part_of_speech": "Noun",
            "dict_form": "明日",
            "dict_reading": "あした",
        },
        {
            "surface": "寒い",
            "reading": "さむい",
            "meaning": "cold",
            "part_of_speech": "i-Adj",
            "dict_form": "寒い",
            "dict_reading": "さむい",
        },
    ],
}


def test_agent_endpoints_open_when_token_unset(client):
    context = client.get("/api/agent/context")
    assert context.status_code == 200
    body = context.json()
    assert "vocabulary" in body
    assert "batch_schema" in body
    assert "example_payload" in body
    assert body["queue_count"] == 0


def test_agent_endpoints_require_credentials_when_auth_enabled(client, monkeypatch):
    monkeypatch.setenv("NEON_AUTH_JWKS_URL", "https://example.test/jwks.json")
    get_settings.cache_clear()

    denied = client.get("/api/agent/context")
    assert denied.status_code == 401

    missing_queue = client.get("/api/practice/queue")
    assert missing_queue.status_code == 401

    get_settings.cache_clear()


def test_agent_words_upsert_without_llm(client):
    created = client.post(
        "/api/agent/words",
        json={
            "words": [
                {"term": "天気", "reading": "てんき", "meaning": "weather", "part_of_speech": "Noun"}
            ]
        },
    )
    assert created.status_code == 200
    assert created.json()["added"] == 1

    updated = client.post(
        "/api/agent/words",
        json={
            "words": [
                {"term": "天気", "reading": "てんき", "meaning": "weather / climate", "part_of_speech": "Noun"}
            ]
        },
    )
    assert updated.status_code == 200
    assert updated.json()["updated"] == 1
    words = client.get("/api/words").json()
    assert words[0]["meaning"] == "weather / climate"


def test_queue_crud_and_validation(client):
    empty = client.post("/api/practice/queue", json={"items": []})
    assert empty.status_code == 422

    too_many = client.post("/api/practice/queue", json={"items": [SAMPLE_ITEM] * 51})
    assert too_many.status_code == 422

    added = client.post("/api/practice/queue", json={"items": [SAMPLE_ITEM, SAMPLE_ITEM]})
    assert added.status_code == 200
    assert added.json() == {"added": 2, "queue_count": 2}

    listed = client.get("/api/practice/queue")
    assert listed.status_code == 200
    assert listed.json()["queue_count"] == 2
    assert listed.json()["items"][0]["japanese"].startswith("今")

    cleared = client.delete("/api/practice/queue")
    assert cleared.status_code == 200
    assert client.get("/api/practice/queue").json()["queue_count"] == 0


def test_delete_single_queue_item_removes_row_and_skips_it(client):
    added = client.post("/api/practice/queue", json={"items": [HOT_TODAY, COLD_TOMORROW]})
    assert added.status_code == 200
    items = client.get("/api/practice/queue").json()["items"]
    assert len(items) == 2
    first_id = items[0]["id"]
    second_id = items[1]["id"]

    missing = client.delete("/api/practice/queue/999999")
    assert missing.status_code == 404

    deleted = client.delete(f"/api/practice/queue/{first_id}")
    assert deleted.status_code == 200
    assert deleted.json() == {"ok": True, "deleted": first_id, "queue_count": 1}

    remaining = client.get("/api/practice/queue").json()["items"]
    assert [item["id"] for item in remaining] == [second_id]
    assert remaining[0]["japanese"] == COLD_TOMORROW["japanese"]

    client.put("/api/settings", json={"generation_mode": "queue_only"})
    card = client.post("/api/practice/next")
    assert card.status_code == 200
    assert card.json()["id"] == f"queue-{second_id}"
    assert card.json()["japanese"] == COLD_TOMORROW["japanese"]
    # Serving does not remove the sentence from the pool.
    assert client.get("/api/practice/queue").json()["queue_count"] == 1

    removed = client.delete(f"/api/practice/queue/{second_id}")
    assert removed.status_code == 200
    assert removed.json()["queue_count"] == 0
    assert client.get("/api/practice/queue").json()["queue_count"] == 0
    gone = client.delete(f"/api/practice/queue/{second_id}")
    assert gone.status_code == 404


def test_context_sorts_least_recently_practiced_first(client):
    client.post(
        "/api/agent/words",
        json={
            "words": [
                {"term": "本", "reading": "ほん", "meaning": "book", "part_of_speech": "Noun"},
                {"term": "映画", "reading": "えいが", "meaning": "movie", "part_of_speech": "Noun"},
            ]
        },
    )
    client.post("/api/practice/queue", json={"items": [{**SAMPLE_ITEM, "known_word_terms": ["本"]}]})
    client.put("/api/settings", json={"generation_mode": "queue_only"})
    client.post("/api/practice/next")

    vocab = client.get("/api/agent/context").json()["vocabulary"]
    assert vocab[0]["term"] == "映画"
    assert vocab[1]["term"] == "本"
    assert vocab[1]["practice_count"] == 1


def test_pool_serve_does_not_consume_and_updates_word_counts(client, fake_llm):
    client.post("/api/seed")
    words = {word["surface"]: word for word in client.get("/api/words").json()}
    item = {
        **SAMPLE_ITEM,
        "known_word_ids": [words["友達"]["id"], words["聞く"]["id"]],
        "known_word_terms": ["友達", "聞く"],
    }
    client.post("/api/practice/queue", json={"items": [item]})
    client.put("/api/settings", json={"generation_mode": "queue_only"})

    card = client.post("/api/practice/next")
    assert card.status_code == 200
    body = card.json()
    assert body["japanese"] == SAMPLE_ITEM["japanese"]
    assert body["new_words"]
    assert fake_llm.generated_calls == []

    updated = {word["surface"]: word for word in client.get("/api/words").json()}
    assert updated["友達"]["practice_count"] == 1
    assert updated["聞く"]["practice_count"] == 1
    listed = client.get("/api/practice/queue").json()
    assert listed["queue_count"] == 1
    assert listed["items"][0]["consumed_at"] is None
    assert client.get("/api/settings").json()["queue_count"] == 1

    again = client.post("/api/practice/next")
    assert again.status_code == 200
    assert again.json()["japanese"] == SAMPLE_ITEM["japanese"]
    assert client.get("/api/practice/queue").json()["queue_count"] == 1
    assert fake_llm.generated_calls == []


def test_pool_random_exclude_id_avoids_immediate_repeat(client):
    client.post("/api/practice/queue", json={"items": [HOT_TODAY, COLD_TOMORROW]})
    client.put("/api/settings", json={"generation_mode": "queue_only"})
    items = client.get("/api/practice/queue").json()["items"]
    first_id = items[0]["id"]
    second_id = items[1]["id"]
    pool_ids = {first_id, second_id}

    seen = set()
    for _ in range(20):
        card = client.post(f"/api/practice/next?exclude_id={first_id}")
        assert card.status_code == 200
        card_id = int(card.json()["id"].removeprefix("queue-"))
        assert card_id != first_id
        assert card_id in pool_ids
        seen.add(card_id)
    assert seen == {second_id}

    for _ in range(20):
        card = client.post(f"/api/practice/next?exclude_id={second_id}")
        assert card.status_code == 200
        card_id = int(card.json()["id"].removeprefix("queue-"))
        assert card_id == first_id

    assert client.get("/api/practice/queue").json()["queue_count"] == 2


def test_single_item_pool_can_repeat_with_exclude_id(client):
    client.post("/api/practice/queue", json={"items": [SAMPLE_ITEM]})
    client.put("/api/settings", json={"generation_mode": "queue_only"})
    item_id = client.get("/api/practice/queue").json()["items"][0]["id"]

    first = client.post("/api/practice/next")
    assert first.status_code == 200
    assert first.json()["id"] == f"queue-{item_id}"

    again = client.post(f"/api/practice/next?exclude_id={item_id}")
    assert again.status_code == 200
    assert again.json()["id"] == f"queue-{item_id}"
    assert client.get("/api/practice/queue").json()["queue_count"] == 1


def test_delete_permanently_removes_from_pool_and_advances(client):
    client.post("/api/practice/queue", json={"items": [HOT_TODAY, COLD_TOMORROW]})
    client.put("/api/settings", json={"generation_mode": "queue_only"})
    items = client.get("/api/practice/queue").json()["items"]
    first_id = items[0]["id"]
    second_id = items[1]["id"]

    client.post("/api/practice/next")
    deleted = client.delete(f"/api/practice/queue/{first_id}")
    assert deleted.status_code == 200
    assert deleted.json()["queue_count"] == 1

    card = client.post(f"/api/practice/next?exclude_id={first_id}")
    assert card.status_code == 200
    assert card.json()["id"] == f"queue-{second_id}"
    assert client.get("/api/practice/queue").json()["queue_count"] == 1


def test_generation_mode_auto_prefers_pool_then_live(client, fake_llm):
    client.post("/api/seed")
    client.put("/api/settings", json={"generation_mode": "auto"})
    client.post("/api/practice/queue", json={"items": [SAMPLE_ITEM]})

    queued = client.post("/api/practice/next").json()
    assert queued["japanese"] == SAMPLE_ITEM["japanese"]
    assert fake_llm.generated_calls == []

    # Pool sentences persist, so another /next still serves the pool.
    again = client.post("/api/practice/next")
    assert again.status_code == 200
    assert again.json()["japanese"] == SAMPLE_ITEM["japanese"]
    assert fake_llm.generated_calls == []

    item_id = client.get("/api/practice/queue").json()["items"][0]["id"]
    client.delete(f"/api/practice/queue/{item_id}")
    live = client.post("/api/practice/next")
    assert live.status_code == 200
    assert fake_llm.generated_calls


def test_generation_mode_queue_only_never_calls_llm(client, fake_llm):
    client.post("/api/seed")
    client.put("/api/settings", json={"generation_mode": "queue_only"})
    empty = client.post("/api/practice/next")
    assert empty.status_code == 409
    assert empty.json()["detail"]["code"] == "queue_empty"
    assert fake_llm.generated_calls == []


def test_generation_mode_live_api_skips_queue(client, fake_llm):
    client.post("/api/seed")
    client.post("/api/practice/queue", json={"items": [SAMPLE_ITEM]})
    client.put("/api/settings", json={"generation_mode": "live_api"})
    card = client.post("/api/practice/next")
    assert card.status_code == 200
    assert fake_llm.generated_calls
    assert client.get("/api/practice/queue").json()["queue_count"] == 1


def test_auto_without_key_or_queue_returns_structured_message(client, monkeypatch):
    client.post("/api/seed")
    client.put("/api/settings", json={"generation_mode": "auto"})
    set_llm_client_factory(LangChainLLMClient)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    get_settings.cache_clear()

    response = client.post("/api/practice/next")
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["code"] == "queue_empty"
    assert "pool is empty" in detail["message"]


def test_queue_kanji_covered_by_vocabulary_allows_empty_new_words(client):
    client.post(
        "/api/agent/words",
        json={
            "words": [
                {"term": "今日", "reading": "きょう", "meaning": "today", "part_of_speech": "Noun"},
                {"term": "暑い", "reading": "あつい", "meaning": "hot", "part_of_speech": "i-Adj"},
            ]
        },
    )
    item = {
        "direction": "jp_to_en",
        "japanese": "今日は暑いです。",
        "english": "It is hot today.",
        "politeness": "polite",
        "new_words": [],
    }
    added = client.post("/api/practice/queue", json={"items": [item]})
    assert added.status_code == 200
    assert added.json() == {"added": 1, "queue_count": 1}


def test_queue_rejects_undeclared_kanji_without_writing_rows(client):
    item = {
        "direction": "jp_to_en",
        "japanese": "今日は暑いです。",
        "english": "It is hot today.",
        "politeness": "polite",
        "new_words": [],
    }
    rejected = client.post("/api/practice/queue", json={"items": [item]})
    assert rejected.status_code == 422
    detail = rejected.json()["detail"]
    assert "Item 0" in detail
    assert "今日は暑いです。" in detail
    assert "今" in detail
    assert "日" in detail
    assert "暑" in detail
    assert "new_words" in detail
    assert client.get("/api/practice/queue").json()["queue_count"] == 0


def test_queue_accepts_sentence_when_missing_kanji_declared_in_new_words(client):
    item = {
        "direction": "jp_to_en",
        "japanese": "今日は暑いです。",
        "english": "It is hot today.",
        "politeness": "polite",
        "tokens": [
            {
                "surface": "今日",
                "reading": "きょう",
                "is_new": True,
                "meaning": "today",
                "pos": "Noun",
                "dict_form": "今日",
                "dict_reading": "きょう",
            },
            {"surface": "は"},
            {
                "surface": "暑い",
                "reading": "あつい",
                "is_new": True,
                "meaning": "hot",
                "pos": "i-Adj",
                "dict_form": "暑い",
                "dict_reading": "あつい",
            },
            {"surface": "です"},
            {"surface": "。"},
        ],
        "new_words": [
            {
                "surface": "今日",
                "reading": "きょう",
                "meaning": "today",
                "part_of_speech": "Noun",
                "dict_form": "今日",
                "dict_reading": "きょう",
            },
            {
                "surface": "暑い",
                "reading": "あつい",
                "meaning": "hot",
                "part_of_speech": "i-Adj",
                "dict_form": "暑い",
                "dict_reading": "あつい",
            },
        ],
    }
    added = client.post("/api/practice/queue", json={"items": [item]})
    assert added.status_code == 200
    assert added.json() == {"added": 1, "queue_count": 1}


def test_queue_accepts_undeclared_kanji_via_is_new_tokens_alone(client):
    item = {
        "direction": "jp_to_en",
        "japanese": "今日は暑いです。",
        "english": "It is hot today.",
        "politeness": "polite",
        "tokens": [
            {
                "surface": "今日",
                "reading": "きょう",
                "is_new": True,
                "meaning": "today",
                "pos": "Noun",
                "dict_form": "今日",
                "dict_reading": "きょう",
            },
            {"surface": "は"},
            {
                "surface": "暑い",
                "reading": "あつい",
                "is_new": True,
                "meaning": "hot",
                "pos": "i-Adj",
                "dict_form": "暑い",
                "dict_reading": "あつい",
            },
            {"surface": "です"},
            {"surface": "。"},
        ],
        "new_words": [],
    }
    added = client.post("/api/practice/queue", json={"items": [item]})
    assert added.status_code == 200
    assert added.json() == {"added": 1, "queue_count": 1}


def test_queue_kanji_rejection_is_atomic_across_batch(client):
    good = {
        "direction": "jp_to_en",
        "japanese": "本です。",
        "english": "It is a book.",
        "politeness": "polite",
        "new_words": [
            {
                "surface": "本",
                "reading": "ほん",
                "meaning": "book",
                "part_of_speech": "Noun",
                "dict_form": "本",
                "dict_reading": "ほん",
            }
        ],
    }
    bad = {
        "direction": "jp_to_en",
        "japanese": "映画です。",
        "english": "It is a movie.",
        "politeness": "polite",
        "new_words": [],
    }
    rejected = client.post("/api/practice/queue", json={"items": [good, bad]})
    assert rejected.status_code == 422
    detail = rejected.json()["detail"]
    assert "Item 1" in detail
    assert "映" in detail
    assert "画" in detail
    assert client.get("/api/practice/queue").json()["queue_count"] == 0
