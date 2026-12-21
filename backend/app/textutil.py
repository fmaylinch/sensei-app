import re

SPLIT_RE = re.compile(r"[\s,、，;；]+")


def parse_word_list(text: str) -> list[str]:
    items: list[str] = []
    seen: set[str] = set()
    for raw in SPLIT_RE.split(text or ""):
        item = raw.strip()
        if not item or item in seen:
            continue
        seen.add(item)
        items.append(item)
    return items


def clamp_new_word_range(minimum: int, maximum: int) -> tuple[int, int]:
    lo = max(0, min(3, minimum))
    hi = max(0, min(3, maximum))
    if lo > hi:
        lo, hi = hi, lo
    return lo, hi
