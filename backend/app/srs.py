"""Lightweight spaced-repetition helpers for the practice pool."""

from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone
from typing import Literal, Sequence

Rating = Literal["easy", "okay", "difficult"]
VALID_RATINGS = frozenset({"easy", "okay", "difficult"})

DIFFICULT_INTERVAL = timedelta(minutes=30)
OKAY_INTERVAL = timedelta(days=2)
EASY_BASE_DAYS = 4
MAX_EASY_DAYS = 60
EASY_STREAK_RETIRE_THRESHOLD = 3

# Higher weight → more likely to be picked among due cards.
RATING_WEIGHTS: dict[str | None, int] = {
    None: 6,
    "difficult": 12,
    "okay": 3,
    "easy": 1,
}


def _aware(value: datetime | None) -> datetime:
    if value is None:
        return datetime.min.replace(tzinfo=timezone.utc)
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def update_easy_streak(current: int, rating: Rating) -> int:
    if rating == "easy":
        return max(0, current) + 1
    return 0


def schedule_next_review(
    rating: Rating, easy_streak: int, *, now: datetime | None = None
) -> datetime:
    """Return the next review time after applying ``rating`` (with updated streak)."""
    moment = now or datetime.now(timezone.utc)
    if rating == "difficult":
        return moment + DIFFICULT_INTERVAL
    if rating == "okay":
        return moment + OKAY_INTERVAL
    exponent = max(0, easy_streak - 1)
    days = min(MAX_EASY_DAYS, EASY_BASE_DAYS * (2**exponent))
    return moment + timedelta(days=days)


def is_due(item, *, now: datetime | None = None) -> bool:
    moment = now or datetime.now(timezone.utc)
    if getattr(item, "next_review_at", None) is None:
        return True
    return _aware(item.next_review_at) <= moment


def _weight_for(item) -> int:
    return RATING_WEIGHTS.get(getattr(item, "last_rating", None), 6)


def _fallback_sort_key(item):
    """Soonest due first, then hardest, then stable id."""
    rating = getattr(item, "last_rating", None)
    difficulty_rank = {"difficult": 0, None: 1, "okay": 2, "easy": 3}.get(rating, 1)
    return (_aware(getattr(item, "next_review_at", None)), difficulty_rank, item.id)


def pick_pool_item(
    pool: Sequence,
    exclude_id: int | None = None,
    *,
    now: datetime | None = None,
    rng: random.Random | None = None,
):
    """Weighted SRS pick with small-pool fallback.

    Prefer due / never-reviewed cards (weighted by last rating). If nothing is
    strictly due, still return a card — soonest-due / most difficult first —
    so "Next sentence" always works. Avoid repeating ``exclude_id`` when the
    pool has more than one item.
    """
    if not pool:
        raise ValueError("practice pool is empty")

    moment = now or datetime.now(timezone.utc)
    chooser = rng.choices if rng is not None else random.choices

    candidates = list(pool)
    if exclude_id is not None and len(pool) > 1:
        filtered = [item for item in pool if item.id != exclude_id]
        if filtered:
            candidates = filtered

    due = [item for item in candidates if is_due(item, now=moment)]
    if due:
        weights = [_weight_for(item) for item in due]
        return chooser(due, weights=weights, k=1)[0]

    return min(candidates, key=_fallback_sort_key)
