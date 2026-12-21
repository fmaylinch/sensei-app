from datetime import datetime, timedelta, timezone

from app.models import GrammarPoint, Word
from app.selection import pick_direction, pick_focus_words, pick_grammar, pick_new_word_count, pick_politeness


def test_selection_prioritizes_least_recently_practiced():
    now = datetime.now(timezone.utc)
    words = [
        Word(id=1, surface="映画", reading="えいが", meaning="movie", pos="Noun", practice_count=4, last_practiced_at=now),
        Word(id=2, surface="本", reading="ほん", meaning="book", pos="Noun", practice_count=1, last_practiced_at=now - timedelta(days=3)),
        Word(id=3, surface="聞く", reading="きく", meaning="listen", pos="Verb", practice_count=0, last_practiced_at=None),
    ]
    chosen = pick_focus_words(words, limit=2)
    assert [word.surface for word in chosen] == ["聞く", "本"]


def test_direction_and_politeness_helpers():
    assert pick_direction("alternating", None) == "jp_to_en"
    assert pick_direction("alternating", "jp_to_en") == "en_to_jp"
    assert pick_direction("en_to_jp", "jp_to_en") == "en_to_jp"
    assert pick_politeness("plain") == "plain"
    assert pick_politeness("polite") == "polite"
    assert pick_new_word_count(2, 2) == 2


def test_pick_grammar_skips_paused_points():
    now = datetime.now(timezone.utc)
    points = [
        GrammarPoint(id=1, name="paused", pattern="x", notes="", example="", active=False, practice_count=0),
        GrammarPoint(
            id=2,
            name="recent",
            pattern="y",
            notes="",
            example="",
            active=True,
            practice_count=3,
            last_practiced_at=now,
        ),
        GrammarPoint(id=3, name="fresh", pattern="z", notes="", example="", active=True, practice_count=0),
    ]
    chosen = pick_grammar(points)
    assert chosen is not None
    assert chosen.name == "fresh"


def test_practice_requires_words(client):
    response = client.post("/api/practice/next")
    assert response.status_code == 400


def test_practice_generation_updates_counts_and_alternates(client, fake_llm):
    client.post("/api/seed")
    first = client.post("/api/practice/next")
    assert first.status_code == 200
    card = first.json()
    assert card["direction"] == "jp_to_en"
    assert card["japanese"].startswith("今")
    assert card["tokens"]
    assert card["new_words"]
    assert card["grammar_name"]
    assert fake_llm.generated_calls[-1]["new_word_count"] in {1, 2}

    words = {word["surface"]: word for word in client.get("/api/words").json()}
    assert words["友達"]["practice_count"] >= 1
    grammar = client.get("/api/grammar").json()
    practiced = [point for point in grammar if point["practice_count"] > 0]
    assert practiced

    client.put("/api/settings", json={"direction_mode": "alternating"})
    second = client.post("/api/practice/next")
    assert second.status_code == 200
    assert second.json()["direction"] == "en_to_jp"


def test_practice_respects_direction_and_politeness_settings(client, fake_llm):
    client.post("/api/seed")
    client.put(
        "/api/settings",
        json={"direction_mode": "en_to_jp", "politeness_style": "plain", "new_words_min": 0, "new_words_max": 0},
    )
    card = client.post("/api/practice/next").json()
    assert card["direction"] == "en_to_jp"
    assert fake_llm.generated_calls[-1]["politeness"] == "plain"
    assert fake_llm.generated_calls[-1]["new_word_count"] == 0
    assert card["politeness"] == "plain"


def test_paused_grammar_is_not_sent_to_llm(client, fake_llm):
    client.post("/api/seed")
    for point in client.get("/api/grammar").json():
        client.patch(f"/api/grammar/{point['id']}", json={"active": False})
    client.post("/api/practice/next")
    assert fake_llm.generated_calls[-1]["grammar"] is None
