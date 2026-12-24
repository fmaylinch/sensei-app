from datetime import datetime, timedelta, timezone
from random import Random

from app.srs import (
    EASY_STREAK_RETIRE_THRESHOLD,
    pick_pool_item,
    schedule_next_review,
    update_easy_streak,
)
from tests.test_agent_queue import COLD_TOMORROW, HOT_TODAY, SAMPLE_ITEM


def _item(**overrides):
    base = {
        "id": 1,
        "next_review_at": None,
        "last_rating": None,
        "easy_streak": 0,
        "review_count": 0,
    }
    base.update(overrides)
    return type("PoolItem", (), base)()


def test_schedule_intervals_and_easy_streak_growth():
    now = datetime(2026, 3, 1, 12, 0, tzinfo=timezone.utc)
    assert schedule_next_review("difficult", 0, now=now) == now + timedelta(minutes=30)
    assert schedule_next_review("okay", 0, now=now) == now + timedelta(days=2)
    assert schedule_next_review("easy", 1, now=now) == now + timedelta(days=4)
    assert schedule_next_review("easy", 2, now=now) == now + timedelta(days=8)
    assert schedule_next_review("easy", 3, now=now) == now + timedelta(days=16)
    assert update_easy_streak(2, "easy") == 3
    assert update_easy_streak(3, "okay") == 0
    assert update_easy_streak(3, "difficult") == 0


def test_pick_prefers_due_and_avoids_exclude_id():
    now = datetime(2026, 3, 1, 12, 0, tzinfo=timezone.utc)
    due_hard = _item(id=1, last_rating="difficult", next_review_at=now - timedelta(hours=1))
    later_easy = _item(
        id=2,
        last_rating="easy",
        next_review_at=now + timedelta(days=5),
    )
    picked = pick_pool_item([due_hard, later_easy], exclude_id=None, now=now, rng=Random(0))
    assert picked.id == 1

    only_other = pick_pool_item([due_hard, later_easy], exclude_id=1, now=now, rng=Random(0))
    assert only_other.id == 2


def test_pick_fallback_when_nothing_due_prefers_soonest():
    now = datetime(2026, 3, 1, 12, 0, tzinfo=timezone.utc)
    soon = _item(id=10, last_rating="okay", next_review_at=now + timedelta(hours=2))
    later = _item(id=11, last_rating="difficult", next_review_at=now + timedelta(days=3))
    picked = pick_pool_item([later, soon], exclude_id=None, now=now)
    assert picked.id == 10

    # With exclude, still returns the remaining not-yet-due card.
    picked_other = pick_pool_item([soon, later], exclude_id=10, now=now)
    assert picked_other.id == 11


def test_single_item_pool_can_repeat_with_exclude():
    now = datetime(2026, 3, 1, 12, 0, tzinfo=timezone.utc)
    only = _item(id=7, next_review_at=now + timedelta(days=1), last_rating="easy")
    assert pick_pool_item([only], exclude_id=7, now=now).id == 7


def test_rate_updates_srs_and_history(client):
    client.post("/api/practice/queue", json={"items": [SAMPLE_ITEM]})
    item_id = client.get("/api/practice/queue").json()["items"][0]["id"]

    rated = client.post(
        "/api/practice/rate",
        json={"queue_item_id": item_id, "rating": "difficult"},
    )
    assert rated.status_code == 200
    body = rated.json()
    assert body["rating"] == "difficult"
    assert body["easy_streak"] == 0
    assert body["review_count"] == 1
    assert body["suggest_retire"] is False
    assert body["next_review_at"] is not None

    again = client.post(
        "/api/practice/rate",
        json={"queue_item_id": item_id, "rating": "easy"},
    )
    assert again.status_code == 200
    assert again.json()["easy_streak"] == 1
    assert again.json()["review_count"] == 2

    for _ in range(EASY_STREAK_RETIRE_THRESHOLD - 1):
        response = client.post(
            "/api/practice/rate",
            json={"queue_item_id": item_id, "rating": "easy"},
        )
        assert response.status_code == 200
    assert response.json()["easy_streak"] >= EASY_STREAK_RETIRE_THRESHOLD
    assert response.json()["suggest_retire"] is True


def test_rate_unknown_item_404(client):
    missing = client.post("/api/practice/rate", json={"queue_item_id": 9999, "rating": "okay"})
    assert missing.status_code == 404


def test_srs_selection_prefers_difficult_due_card(client):
    client.post("/api/practice/queue", json={"items": [HOT_TODAY, COLD_TOMORROW]})
    client.put("/api/settings", json={"generation_mode": "queue_only"})
    items = client.get("/api/practice/queue").json()["items"]
    hot_id = next(item["id"] for item in items if item["japanese"] == HOT_TODAY["japanese"])
    cold_id = next(item["id"] for item in items if item["japanese"] == COLD_TOMORROW["japanese"])

    client.post("/api/practice/rate", json={"queue_item_id": hot_id, "rating": "difficult"})
    client.post("/api/practice/rate", json={"queue_item_id": cold_id, "rating": "easy"})
    # Push the easy card far into the future via a second easy rating.
    client.post("/api/practice/rate", json={"queue_item_id": cold_id, "rating": "easy"})

    seen = set()
    for _ in range(12):
        card = client.post(f"/api/practice/next?exclude_id={cold_id}")
        assert card.status_code == 200
        seen.add(card.json()["id"])
    assert seen == {f"queue-{hot_id}"}


def test_stats_and_weak_spots_survive_card_deletion(client):
    client.post(
        "/api/practice/queue",
        json={
            "items": [
                {**HOT_TODAY, "grammar_name": "Desu/Masu", "direction": "jp_to_en", "politeness": "polite"},
                {
                    **COLD_TOMORROW,
                    "grammar_name": "I-adjective",
                    "direction": "en_to_jp",
                    "politeness": "plain",
                },
            ]
        },
    )
    items = client.get("/api/practice/queue").json()["items"]
    first_id = items[0]["id"]
    second_id = items[1]["id"]

    client.post("/api/practice/rate", json={"queue_item_id": first_id, "rating": "difficult"})
    client.post("/api/practice/rate", json={"queue_item_id": first_id, "rating": "difficult"})
    client.post("/api/practice/rate", json={"queue_item_id": second_id, "rating": "easy"})

    deleted = client.delete(f"/api/practice/queue/{first_id}")
    assert deleted.status_code == 200

    stats = client.get("/api/practice/stats")
    assert stats.status_code == 200
    body = stats.json()
    assert body["reviews_all_time"] == 3
    assert body["ratings"]["difficult"] == 2
    assert body["ratings"]["easy"] == 1
    assert body["pool_count"] == 1
    grammar = {bucket["key"]: bucket for bucket in body["by_grammar"]}
    assert grammar["Desu/Masu"]["difficult"] == 2
    assert grammar["I-adjective"]["easy"] == 1

    context = client.get("/api/agent/context")
    assert context.status_code == 200
    ctx = context.json()
    assert ctx["review_stats"]["reviews_all_time"] == 3
    assert ctx["review_stats"]["ratings"]["difficult"] == 2
    weak_grammar = {item["key"]: item for item in ctx["weak_spots"]["grammar"]}
    assert "Desu/Masu" in weak_grammar
    assert weak_grammar["Desu/Masu"]["difficult"] == 2
    assert ctx["weak_spots"]["directions"]
    assert ctx["weak_spots"]["politeness"]


def test_pool_exclude_id_still_avoids_immediate_repeat(client):
    client.post("/api/practice/queue", json={"items": [HOT_TODAY, COLD_TOMORROW]})
    client.put("/api/settings", json={"generation_mode": "queue_only"})
    items = client.get("/api/practice/queue").json()["items"]
    first_id = items[0]["id"]
    second_id = items[1]["id"]

    for _ in range(10):
        card = client.post(f"/api/practice/next?exclude_id={first_id}")
        assert card.status_code == 200
        assert card.json()["id"] == f"queue-{second_id}"
