def test_grammar_crud_and_toggle(client):
    created = client.post(
        "/api/grammar",
        json={
            "name": "because (から)",
            "pattern": "[clause] + から",
            "notes": "State a reason",
            "example": "美味しいからよく食べます",
        },
    )
    assert created.status_code == 200
    point = created.json()
    assert point["active"] is True
    grammar_id = point["id"]

    duplicate = client.post("/api/grammar", json={"name": "because (から)", "pattern": "から"})
    assert duplicate.status_code == 409

    paused = client.patch(f"/api/grammar/{grammar_id}", json={"active": False})
    assert paused.status_code == 200
    assert paused.json()["active"] is False

    edited = client.patch(
        f"/api/grammar/{grammar_id}",
        json={"notes": "Give a reason or cause", "active": True},
    )
    assert edited.json()["notes"] == "Give a reason or cause"
    assert edited.json()["active"] is True

    listed = client.get("/api/grammar")
    assert listed.status_code == 200
    assert len(listed.json()) == 1

    deleted = client.delete(f"/api/grammar/{grammar_id}")
    assert deleted.status_code == 200
    assert client.get("/api/grammar").json() == []
