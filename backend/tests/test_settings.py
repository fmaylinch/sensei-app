def test_settings_round_trip(client):
    current = client.get("/api/settings")
    assert current.status_code == 200
    body = current.json()
    assert body["direction_mode"] == "alternating"
    assert body["new_words_min"] == 1
    assert body["new_words_max"] == 2
    assert body["llm_model"] == "openai:gpt-4o-mini"
    assert body["database"] == "sqlite"
    assert body["generation_mode"] == "auto"
    assert body["queue_count"] == 0

    updated = client.put(
        "/api/settings",
        json={
            "furigana_default": False,
            "grammar_hint_default": True,
            "direction_mode": "en_to_jp",
            "politeness_style": "plain",
            "new_words_min": 0,
            "new_words_max": 1,
            "llm_model_override": "openai:gpt-4o",
        },
    )
    assert updated.status_code == 200
    saved = updated.json()
    assert saved["furigana_default"] is False
    assert saved["grammar_hint_default"] is True
    assert saved["direction_mode"] == "en_to_jp"
    assert saved["politeness_style"] == "plain"
    assert saved["new_words_min"] == 0
    assert saved["new_words_max"] == 1
    assert saved["effective_llm_model"] == "openai:gpt-4o"

    clamped = client.put("/api/settings", json={"new_words_min": 3, "new_words_max": 1})
    assert clamped.json()["new_words_min"] == 1
    assert clamped.json()["new_words_max"] == 3


def test_prompt_templates(client):
    url = "/api/settings"
    assert client.get(url).json()["prompt_templates"] == {}
    templates = {
        "batch": "GET {{base_url}}/api/agent/context",
        "instructions": "Bearer {{token}}",
        "feedback": "添削してください\n{{attempt}}",
    }
    assert client.put(url, json={"prompt_templates": templates}).status_code == 200
    client.put(url, json={"generation_mode": "queue_only"})
    assert client.get(url).json()["prompt_templates"] == templates
    for invalid in [
        {"other": "test"},
        {"batch": "  "},
        {"feedback": "x" * 12001},
        {"instructions": "Bearer sensei_" + "a" * 43},
    ]:
        assert client.put(url, json={"prompt_templates": invalid}).status_code == 422
    reset = client.put(url, json={"prompt_templates": {}}).json()
    assert reset["prompt_templates"] == {}
    assert reset["generation_mode"] == "queue_only"
