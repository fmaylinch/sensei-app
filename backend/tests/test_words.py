def test_import_words_enriches_and_deduplicates(client):
    first = client.post("/api/words", json={"text": "聞く、美味しい\n聞く"})
    assert first.status_code == 200
    body = first.json()
    assert len(body["added"]) == 2
    surfaces = {word["surface"] for word in body["added"]}
    assert surfaces == {"聞く", "美味しい"}
    heard = next(word for word in body["added"] if word["surface"] == "聞く")
    assert heard["reading"] == "きく"
    assert heard["meaning"] == "to listen, to ask"
    assert heard["pos"] == "Verb"

    second = client.post("/api/words", json={"text": "聞く 天気"})
    assert second.status_code == 200
    again = second.json()
    assert [word["surface"] for word in again["added"]] == ["天気"]
    assert "聞く" in again["skipped"]

    listed = client.get("/api/words")
    assert listed.status_code == 200
    assert len(listed.json()) == 3


def test_search_edit_and_delete_words(client):
    client.post("/api/words", json={"text": "聞く 美味しい"})
    found = client.get("/api/words", params={"q": "delicious"})
    assert found.status_code == 200
    assert len(found.json()) == 1
    word_id = found.json()[0]["id"]

    patched = client.patch(f"/api/words/{word_id}", json={"meaning": "tasty"})
    assert patched.status_code == 200
    assert patched.json()["meaning"] == "tasty"

    deleted = client.delete(f"/api/words/{word_id}")
    assert deleted.status_code == 200
    remaining = client.get("/api/words")
    assert [word["surface"] for word in remaining.json()] == ["聞く"]


def test_add_complete_word_without_llm(client):
    response = client.post(
        "/api/words",
        json={"surface": "今", "reading": "いま", "meaning": "now", "pos": "Noun"},
    )
    assert response.status_code == 200
    added = response.json()["added"][0]
    assert added["surface"] == "今"
    assert added["reading"] == "いま"

    again = client.post(
        "/api/words",
        json={"surface": "今", "reading": "いま", "meaning": "now", "pos": "Noun"},
    )
    assert again.status_code == 200
    listed = client.get("/api/words")
    assert len(listed.json()) == 1


def test_seed_does_not_overwrite_user_words(client):
    client.post(
        "/api/words",
        json={"surface": "聞く", "reading": "きく", "meaning": "custom meaning", "pos": "Verb"},
    )
    seeded = client.post("/api/seed")
    assert seeded.status_code == 200
    words = {word["surface"]: word for word in client.get("/api/words").json()}
    assert words["聞く"]["meaning"] == "custom meaning"
    assert "本" in words
    grammar = client.get("/api/grammar").json()
    assert len(grammar) >= 4
