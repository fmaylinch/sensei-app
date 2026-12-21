from __future__ import annotations

import random
from datetime import datetime, timezone

from app.models import GrammarPoint, Word
from app.schemas import Politeness, PolitenessStyle, PracticeDirection


def _aware(value: datetime | None) -> datetime:
    if value is None:
        return datetime.min.replace(tzinfo=timezone.utc)
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def pick_focus_words(words: list[Word], limit: int = 5) -> list[Word]:
    """Prioritize never-practiced words, then least recently practiced."""
    ranked = sorted(
        words,
        key=lambda word: (
            word.last_practiced_at is not None,
            _aware(word.last_practiced_at),
            word.practice_count,
            word.id,
        ),
    )
    if not ranked:
        return []
    chosen = ranked[: max(1, min(limit, len(ranked)))]
    return chosen


def pick_grammar(points: list[GrammarPoint]) -> GrammarPoint | None:
    active = [point for point in points if point.active]
    if not active:
        return None
    ranked = sorted(
        active,
        key=lambda point: (
            point.last_practiced_at is not None,
            _aware(point.last_practiced_at),
            point.practice_count,
            point.id,
        ),
    )
    return ranked[0]


def pick_direction(mode: str, last_direction: str | None) -> PracticeDirection:
    if mode == "jp_to_en":
        return "jp_to_en"
    if mode == "en_to_jp":
        return "en_to_jp"
    if last_direction == "jp_to_en":
        return "en_to_jp"
    return "jp_to_en"


def pick_politeness(style: PolitenessStyle | str, rng: random.Random | None = None) -> Politeness:
    if style == "polite":
        return "polite"
    if style == "plain":
        return "plain"
    chooser = rng or random
    return chooser.choice(["plain", "polite"])


def pick_new_word_count(minimum: int, maximum: int, rng: random.Random | None = None) -> int:
    lo = max(0, min(3, minimum))
    hi = max(0, min(3, maximum))
    if lo > hi:
        lo, hi = hi, lo
    chooser = rng or random
    return chooser.randint(lo, hi)
