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
        {"surface": "友達", "reading": "ともだち"},
        {"surface": "と"},
        {"surface": "音楽", "reading": "おんがく", "is_new": True, "meaning": "music", "pos": "Noun"},
        {"surface": "を"},
        {"surface": "聞いています", "reading": "きいています"},
        {"surface": "。"},
    ],
    "grammar_name": "Progressive て-form",
    "grammar_pattern": "〜ています",
    "known_word_terms": ["友達", "聞く"],
    "new_words": [
        {"surface": "今", "reading": "いま", "meaning": "now", "part_of_speech": "Noun"},
        {"surface": "音楽", "reading": "おんがく", "meaning": "music", "part_of_speech": "Noun"},
    ],
    "notes": "Queued practice sentence",
}


def test_agent_endpoints_open_when_token_unset(client):
    context = client.get("/api/agent/context")
    assert context.status_code == 200
    body = context.json()
    assert "vocabulary" in body
    assert "batch_schema" in body
    assert "example_payload" in body
    assert body["queue_count"] == 0


def test_agent_endpoints_require_token_when_set(client, monkeypatch):
    monkeypatch.setenv("SENSEI_API_TOKEN", "secret-token")
    get_settings.cache_clear()

    denied = client.get("/api/agent/context")
    assert denied.status_code == 401

    bearer = client.get("/api/agent/context", headers={"Authorization": "Bearer secret-token"})
    assert bearer.status_code == 200

    header = client.get("/api/practice/queue", headers={"X-API-Key": "secret-token"})
    assert header.status_code == 200

    wrong = client.post(
        "/api/practice/queue",
        json={"items": [SAMPLE_ITEM]},
        headers={"Authorization": "Bearer nope"},
    )
    assert wrong.status_code == 401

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


def test_queue_consumption_updates_word_counts(client, fake_llm):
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
    assert client.get("/api/practice/queue").json()["queue_count"] == 0


def test_generation_mode_auto_prefers_queue_then_live(client, fake_llm):
    client.post("/api/seed")
    client.put("/api/settings", json={"generation_mode": "auto"})
    client.post("/api/practice/queue", json={"items": [SAMPLE_ITEM]})

    queued = client.post("/api/practice/next").json()
    assert queued["japanese"] == SAMPLE_ITEM["japanese"]
    assert fake_llm.generated_calls == []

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
    assert "queue is empty" in detail["message"]
