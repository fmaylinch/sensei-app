import os
import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.llm import LLMError, LangChainLLMClient, get_llm_client
from app.models import (
    LEGACY_USER_ID,
    LOCAL_USER_ID,
    AppSettings,
    GrammarPoint,
    PracticeQueueItem,
    ReviewHistory,
    UserApiToken,
    Word,
    utcnow,
)
from app.schemas import (
    QUEUE_BATCH_SCHEMA,
    QUEUE_EXAMPLE_PAYLOAD,
    AgentWordIn,
    GrammarCreate,
    GrammarUpdate,
    PracticeCard,
    QueueItemIn,
    QueueNewWord,
    Rating,
    SentenceToken,
    SettingsUpdate,
    WordCreate,
    WordUpdate,
)
from app.srs import (
    EASY_STREAK_RETIRE_THRESHOLD,
    is_due,
    pick_pool_item,
    schedule_next_review,
    update_easy_streak,
)
from app.seed_data import SAMPLE_GRAMMAR, SAMPLE_WORDS
from app.selection import (
    _aware,
    pick_direction,
    pick_focus_words,
    pick_grammar,
    pick_new_word_count,
    pick_politeness,
)
from app.textutil import clamp_new_word_range, parse_word_list
from app.config import get_settings
from app import llm as llm_module
from app.auth import generate_api_token, hash_api_token, token_display_prefix


def claim_legacy_data(db: Session, user_id: str) -> None:
    if user_id in {LEGACY_USER_ID, LOCAL_USER_ID}:
        return
    owns_words = db.scalar(select(Word.id).where(Word.user_id == user_id).limit(1))
    owns_grammar = db.scalar(select(GrammarPoint.id).where(GrammarPoint.user_id == user_id).limit(1))
    owns_queue = db.scalar(
        select(PracticeQueueItem.id).where(PracticeQueueItem.user_id == user_id).limit(1)
    )
    owns_settings = db.scalar(select(AppSettings.id).where(AppSettings.user_id == user_id).limit(1))
    if owns_words or owns_grammar or owns_queue or owns_settings:
        return

    legacy_exists = any(
        db.scalar(select(model.id).where(model.user_id == LEGACY_USER_ID).limit(1))
        for model in (Word, GrammarPoint, PracticeQueueItem, AppSettings)
    )
    if not legacy_exists:
        return

    for model in (Word, GrammarPoint, PracticeQueueItem, AppSettings):
        rows = list(db.scalars(select(model).where(model.user_id == LEGACY_USER_ID)))
        for row in rows:
            row.user_id = user_id
    db.commit()


def get_or_create_settings(db: Session, user_id: str) -> AppSettings:
    row = db.scalar(select(AppSettings).where(AppSettings.user_id == user_id))
    if row is None:
        row = AppSettings(user_id=user_id)
        db.add(row)
        db.commit()
        db.refresh(row)
    return row


def settings_payload(db: Session, user_id: str) -> dict:
    row = get_or_create_settings(db, user_id)
    env_model = get_settings().llm_model
    override = row.llm_model_override
    return {
        "prompt_templates": row.prompt_templates or {},
        "furigana_default": row.furigana_default,
        "politeness_hint_default": row.politeness_hint_default,
        "grammar_hint_default": row.grammar_hint_default,
        "direction_mode": row.direction_mode,
        "politeness_style": row.politeness_style,
        "new_words_min": row.new_words_min,
        "new_words_max": row.new_words_max,
        "llm_model_override": override,
        "llm_model": env_model,
        "effective_llm_model": override or env_model,
        "database": get_settings().database_kind,
        "generation_mode": row.generation_mode or "auto",
        "queue_count": practice_pool_count(db, user_id),
        "llm_configured": llm_is_configured(),
    }


def update_settings(db: Session, user_id: str, payload: SettingsUpdate) -> dict:
    row = get_or_create_settings(db, user_id)
    data = payload.model_dump(exclude_unset=True)
    for key, value in data.items():
        setattr(row, key, value)
    lo, hi = clamp_new_word_range(row.new_words_min, row.new_words_max)
    row.new_words_min = lo
    row.new_words_max = hi
    row.updated_at = utcnow()
    db.commit()
    db.refresh(row)
    return settings_payload(db, user_id)


def list_words(db: Session, user_id: str, query: str | None = None) -> list[Word]:
    stmt = select(Word).where(Word.user_id == user_id).order_by(Word.created_at.desc(), Word.id.desc())
    if query:
        like = f"%{query.strip()}%"
        stmt = stmt.where(
            or_(
                Word.surface.ilike(like),
                Word.reading.ilike(like),
                Word.meaning.ilike(like),
                Word.pos.ilike(like),
            )
        )
    return list(db.scalars(stmt))


def _existing_surfaces(db: Session, user_id: str) -> set[str]:
    return set(db.scalars(select(Word.surface).where(Word.user_id == user_id)))


def _owned_word(db: Session, user_id: str, word_id: int) -> Word:
    word = db.scalar(select(Word).where(Word.id == word_id, Word.user_id == user_id))
    if word is None:
        raise HTTPException(status_code=404, detail="Word not found")
    return word


def add_complete_word(db: Session, user_id: str, payload: WordCreate) -> Word:
    surface = (payload.surface or "").strip()
    if not surface:
        raise HTTPException(status_code=400, detail="surface is required")
    existing = db.scalar(select(Word).where(Word.user_id == user_id, Word.surface == surface))
    if existing:
        return existing
    word = Word(
        user_id=user_id,
        surface=surface,
        reading=(payload.reading or "").strip(),
        meaning=(payload.meaning or "").strip(),
        pos=(payload.pos or "").strip(),
    )
    db.add(word)
    db.commit()
    db.refresh(word)
    return word


def import_words(db: Session, user_id: str, text: str) -> tuple[list[Word], list[str]]:
    parsed = parse_word_list(text)
    if not parsed:
        raise HTTPException(status_code=400, detail="Paste at least one Japanese word")

    existing = _existing_surfaces(db, user_id)
    skipped = [item for item in parsed if item in existing]
    pending = [item for item in parsed if item not in existing]
    if not pending:
        return [], skipped or parsed

    settings = get_or_create_settings(db, user_id)
    client = get_llm_client(settings.llm_model_override or get_settings().llm_model)
    try:
        enriched = client.enrich_words(pending)
    except LLMError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    added: list[Word] = []
    seen = set(existing)
    for item in enriched:
        surface = item.surface.strip() or item.input.strip()
        if surface in seen:
            skipped.append(item.input)
            continue
        word = Word(
            user_id=user_id,
            surface=surface,
            reading=item.reading,
            meaning=item.meaning,
            pos=item.pos,
        )
        db.add(word)
        added.append(word)
        seen.add(surface)
    db.commit()
    for word in added:
        db.refresh(word)
    return added, skipped


def create_words(db: Session, user_id: str, payload: WordCreate) -> dict:
    if payload.text:
        added, skipped = import_words(db, user_id, payload.text)
        if added:
            message = f"Added {len(added)} word{'s' if len(added) != 1 else ''} with auto-filled reading and meaning."
        else:
            message = "Those words are already in your list."
        return {"added": added, "skipped": skipped, "message": message}

    if payload.surface and payload.reading and payload.meaning:
        word = add_complete_word(db, user_id, payload)
        return {
            "added": [word],
            "skipped": [],
            "message": "Saved word.",
        }

    if payload.surface:
        added, skipped = import_words(db, user_id, payload.surface)
        message = (
            f"Added {len(added)} word{'s' if len(added) != 1 else ''} with auto-filled reading and meaning."
            if added
            else "Those words are already in your list."
        )
        return {"added": added, "skipped": skipped, "message": message}

    raise HTTPException(status_code=400, detail="Provide text or a word surface")


def update_word(db: Session, user_id: str, word_id: int, payload: WordUpdate) -> Word:
    word = _owned_word(db, user_id, word_id)
    data = payload.model_dump(exclude_unset=True)
    if "surface" in data and data["surface"]:
        surface = data["surface"].strip()
        clash = db.scalar(
            select(Word).where(Word.user_id == user_id, Word.surface == surface, Word.id != word_id)
        )
        if clash:
            raise HTTPException(status_code=409, detail="Another word already uses that surface")
        word.surface = surface
    for field in ("reading", "meaning", "pos"):
        if field in data and data[field] is not None:
            setattr(word, field, data[field].strip())
    word.updated_at = utcnow()
    db.commit()
    db.refresh(word)
    return word


def delete_word(db: Session, user_id: str, word_id: int) -> None:
    word = _owned_word(db, user_id, word_id)
    db.delete(word)
    db.commit()


def list_grammar(db: Session, user_id: str) -> list[GrammarPoint]:
    return list(
        db.scalars(
            select(GrammarPoint)
            .where(GrammarPoint.user_id == user_id)
            .order_by(GrammarPoint.created_at.desc(), GrammarPoint.id.desc())
        )
    )


def _owned_grammar(db: Session, user_id: str, grammar_id: int) -> GrammarPoint:
    point = db.scalar(
        select(GrammarPoint).where(GrammarPoint.id == grammar_id, GrammarPoint.user_id == user_id)
    )
    if point is None:
        raise HTTPException(status_code=404, detail="Grammar point not found")
    return point


def create_grammar(db: Session, user_id: str, payload: GrammarCreate) -> GrammarPoint:
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Grammar name is required")
    existing = db.scalar(
        select(GrammarPoint).where(GrammarPoint.user_id == user_id, GrammarPoint.name == name)
    )
    if existing:
        raise HTTPException(status_code=409, detail="That grammar point is already in your list")
    point = GrammarPoint(
        user_id=user_id,
        name=name,
        pattern=payload.pattern.strip(),
        notes=payload.notes.strip(),
        example=payload.example.strip(),
        active=payload.active,
    )
    db.add(point)
    db.commit()
    db.refresh(point)
    return point


def update_grammar(db: Session, user_id: str, grammar_id: int, payload: GrammarUpdate) -> GrammarPoint:
    point = _owned_grammar(db, user_id, grammar_id)
    data = payload.model_dump(exclude_unset=True)
    if "name" in data and data["name"]:
        name = data["name"].strip()
        clash = db.scalar(
            select(GrammarPoint).where(
                GrammarPoint.user_id == user_id,
                GrammarPoint.name == name,
                GrammarPoint.id != grammar_id,
            )
        )
        if clash:
            raise HTTPException(status_code=409, detail="Another grammar point already uses that name")
        point.name = name
    for field in ("pattern", "notes", "example"):
        if field in data and data[field] is not None:
            setattr(point, field, data[field].strip())
    if "active" in data and data["active"] is not None:
        point.active = data["active"]
    point.updated_at = utcnow()
    db.commit()
    db.refresh(point)
    return point


def delete_grammar(db: Session, user_id: str, grammar_id: int) -> None:
    point = _owned_grammar(db, user_id, grammar_id)
    db.delete(point)
    db.commit()


def seed_samples(db: Session, user_id: str) -> dict:
    existing_words = _existing_surfaces(db, user_id)
    existing_grammar = set(
        db.scalars(select(GrammarPoint.name).where(GrammarPoint.user_id == user_id))
    )
    words_added = 0
    grammar_added = 0
    for item in SAMPLE_WORDS:
        if item["surface"] in existing_words:
            continue
        db.add(Word(user_id=user_id, **item))
        words_added += 1
    for item in SAMPLE_GRAMMAR:
        if item["name"] in existing_grammar:
            continue
        db.add(GrammarPoint(user_id=user_id, **item))
        grammar_added += 1
    db.commit()
    if words_added == 0 and grammar_added == 0:
        message = "Sample words and grammar are already in your lists."
    else:
        message = f"Loaded {words_added} sample words and {grammar_added} grammar points."
    return {"words_added": words_added, "grammar_added": grammar_added, "message": message}


def _word_dict(word: Word) -> dict[str, str]:
    return {
        "surface": word.surface,
        "reading": word.reading,
        "meaning": word.meaning,
        "pos": word.pos,
    }


def _mark_practiced_words(db: Session, user_id: str, surfaces: set[str]) -> None:
    if not surfaces:
        return
    now = datetime.now(timezone.utc)
    words = list(db.scalars(select(Word).where(Word.user_id == user_id, Word.surface.in_(surfaces))))
    for word in words:
        word.practice_count += 1
        word.last_practiced_at = now


def llm_is_configured() -> bool:
    settings = get_settings()
    if settings.sensei_demo_llm:
        return True
    if llm_module._client_factory is not LangChainLLMClient:
        return True
    model = settings.llm_model
    provider = model.split(":", 1)[0] if ":" in model else "openai"
    env_map = {
        "openai": ["OPENAI_API_KEY"],
        "anthropic": ["ANTHROPIC_API_KEY"],
        "google": ["GOOGLE_API_KEY", "GEMINI_API_KEY"],
        "google_genai": ["GOOGLE_API_KEY", "GEMINI_API_KEY"],
        "google_vertexai": ["GOOGLE_API_KEY", "GEMINI_API_KEY"],
        "xai": ["XAI_API_KEY"],
        "groq": ["GROQ_API_KEY"],
    }
    keys = env_map.get(provider, ["OPENAI_API_KEY"])
    if settings.openai_api_key and provider == "openai":
        return True
    return any(os.getenv(key) for key in keys)


def practice_pool_count(db: Session, user_id: str) -> int:
    return len(
        list(
            db.scalars(
                select(PracticeQueueItem.id).where(PracticeQueueItem.user_id == user_id)
            )
        )
    )


def list_practice_pool(db: Session, user_id: str) -> list[PracticeQueueItem]:
    return list(
        db.scalars(
            select(PracticeQueueItem)
            .where(PracticeQueueItem.user_id == user_id)
            .order_by(PracticeQueueItem.created_at.asc(), PracticeQueueItem.id.asc())
        )
    )


def _normalize_tokens(item: QueueItemIn) -> list[dict]:
    if item.tokens:
        return [token.model_dump() for token in item.tokens]
    return [SentenceToken(surface=item.japanese).model_dump()]


KANJI_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]")


def extract_kanji(text: str) -> list[str]:
    """Return kanji characters in order of appearance, deduplicated."""
    seen: set[str] = set()
    ordered: list[str] = []
    for char in KANJI_RE.findall(text or ""):
        if char in seen:
            continue
        seen.add(char)
        ordered.append(char)
    return ordered


def _kanji_from_text(*texts: str | None) -> set[str]:
    chars: set[str] = set()
    for text in texts:
        if text:
            chars.update(KANJI_RE.findall(text))
    return chars


def _allowed_kanji_for_item(item: QueueItemIn, vocabulary_kanji: set[str]) -> set[str]:
    allowed = set(vocabulary_kanji)
    for word in item.new_words:
        allowed.update(_kanji_from_text(word.surface, word.dict_form))
    for token in item.tokens:
        if token.is_new:
            allowed.update(_kanji_from_text(token.surface, token.dict_form))
    return allowed


def _validate_queue_kanji_coverage(db: Session, user_id: str, items: list[QueueItemIn]) -> None:
    vocabulary_surfaces = list(db.scalars(select(Word.surface).where(Word.user_id == user_id)))
    vocabulary_kanji = _kanji_from_text(*vocabulary_surfaces)

    for index, item in enumerate(items):
        sentence_kanji = extract_kanji(item.japanese)
        if not sentence_kanji:
            continue
        allowed = _allowed_kanji_for_item(item, vocabulary_kanji)
        missing = [char for char in sentence_kanji if char not in allowed]
        if not missing:
            continue
        missing_list = "、".join(missing)
        raise HTTPException(
            status_code=422,
            detail=(
                f"Item {index}: sentence «{item.japanese}» contains undeclared kanji: {missing_list}. "
                "Declare the new words containing those kanji in `new_words` with "
                "`surface`, `reading`, `meaning`, `part_of_speech`, `dict_form`, and `dict_reading` "
                '(and mark matching `tokens` with `"is_new": true`).'
            ),
        )


def enqueue_practice_items(db: Session, user_id: str, items: list[QueueItemIn]) -> dict:
    _validate_queue_kanji_coverage(db, user_id, items)
    added = 0
    for item in items:
        db.add(
            PracticeQueueItem(
                user_id=user_id,
                direction=item.direction,
                japanese=item.japanese,
                english=item.english,
                politeness=item.politeness,
                tokens=_normalize_tokens(item),
                grammar_name=item.grammar_name,
                grammar_pattern=item.grammar_pattern,
                known_word_ids=item.known_word_ids,
                known_word_terms=item.known_word_terms,
                new_words=[word.model_dump() for word in item.new_words],
                notes=item.notes or item.note,
            )
        )
        added += 1
    db.commit()
    return {"added": added, "queue_count": practice_pool_count(db, user_id)}


def clear_practice_pool(db: Session, user_id: str) -> dict:
    items = list_practice_pool(db, user_id)
    for item in items:
        db.delete(item)
    db.commit()
    return {"ok": True, "cleared": len(items), "queue_count": 0}


def delete_practice_queue_item(db: Session, user_id: str, item_id: int) -> dict:
    item = db.scalar(
        select(PracticeQueueItem).where(
            PracticeQueueItem.id == item_id,
            PracticeQueueItem.user_id == user_id,
        )
    )
    if item is None:
        raise HTTPException(status_code=404, detail="Practice queue item not found")
    db.delete(item)
    db.commit()
    return {"ok": True, "deleted": item_id, "queue_count": practice_pool_count(db, user_id)}


def _queue_new_words_to_tokens(raw_words: list[dict], known_surfaces: set[str]) -> list[SentenceToken]:
    tokens: list[SentenceToken] = []
    seen: set[str] = set()
    for raw in raw_words:
        word = QueueNewWord.model_validate(raw)
        key = word.dict_form or word.surface
        if key in known_surfaces or key in seen:
            continue
        seen.add(key)
        tokens.append(
            SentenceToken(
                surface=word.surface,
                reading=word.reading or None,
                is_new=True,
                meaning=word.meaning or None,
                pos=word.part_of_speech or None,
                dict_form=word.dict_form or word.surface,
                dict_reading=word.dict_reading or word.reading or None,
            )
        )
    return tokens


def _mark_practiced_ids_and_terms(
    db: Session, user_id: str, word_ids: list[int], terms: list[str]
) -> list[str]:
    words: list[Word] = []
    if word_ids:
        words.extend(
            list(db.scalars(select(Word).where(Word.user_id == user_id, Word.id.in_(word_ids))))
        )
    if terms:
        words.extend(
            list(db.scalars(select(Word).where(Word.user_id == user_id, Word.surface.in_(terms))))
        )
    unique: dict[int, Word] = {word.id: word for word in words}
    now = datetime.now(timezone.utc)
    for word in unique.values():
        word.practice_count += 1
        word.last_practiced_at = now
    return [word.surface for word in unique.values()]


def serve_queued_card(db: Session, user_id: str, item: PracticeQueueItem) -> PracticeCard:
    words = list(db.scalars(select(Word).where(Word.user_id == user_id)))
    known_surfaces = {word.surface for word in words}
    practiced = _mark_practiced_ids_and_terms(
        db, user_id, item.known_word_ids or [], item.known_word_terms or []
    )

    grammar = None
    if item.grammar_name:
        grammar = db.scalar(
            select(GrammarPoint).where(
                GrammarPoint.user_id == user_id, GrammarPoint.name == item.grammar_name
            )
        )
        if grammar is not None:
            grammar.practice_count += 1
            grammar.last_practiced_at = datetime.now(timezone.utc)

    settings = get_or_create_settings(db, user_id)
    settings.last_direction = item.direction
    db.commit()

    tokens = [SentenceToken.model_validate(token) for token in (item.tokens or [])]
    if not tokens:
        tokens = [SentenceToken(surface=item.japanese)]
    new_words = _queue_new_words_to_tokens(item.new_words or [], known_surfaces)
    if not new_words:
        new_words = [
            token
            for token in tokens
            if token.is_new and (token.dict_form or token.surface) not in known_surfaces
        ]

    easy_streak = int(item.easy_streak or 0)
    last_rating = item.last_rating if item.last_rating in {"easy", "okay", "difficult"} else None
    return PracticeCard(
        id=f"queue-{item.id}",
        direction=item.direction if item.direction in {"jp_to_en", "en_to_jp"} else "jp_to_en",  # type: ignore[arg-type]
        politeness=item.politeness if item.politeness in {"plain", "polite"} else "plain",  # type: ignore[arg-type]
        japanese=item.japanese,
        english=item.english,
        tokens=tokens,
        new_words=new_words,
        grammar_id=grammar.id if grammar else None,
        grammar_name=item.grammar_name,
        grammar_pattern=item.grammar_pattern,
        note=item.notes,
        focus_words=practiced,
        last_rating=last_rating,  # type: ignore[arg-type]
        easy_streak=easy_streak,
        review_count=int(item.review_count or 0),
        next_review_at=item.next_review_at,
        suggest_retire=easy_streak >= EASY_STREAK_RETIRE_THRESHOLD,
    )


def _empty_queue_error(mode: str) -> HTTPException:
    return HTTPException(
        status_code=409,
        detail={
            "code": "queue_empty",
            "message": (
                "The practice pool is empty"
                + (
                    " and no LLM API key is configured."
                    if mode == "auto"
                    else "."
                )
                + " Import a JSON batch or ask an agent to POST /api/practice/queue."
            ),
            "queue_count": 0,
            "generation_mode": mode,
        },
    )


def rate_practice_card(db: Session, user_id: str, queue_item_id: int, rating: Rating) -> dict:
    item = db.scalar(
        select(PracticeQueueItem).where(
            PracticeQueueItem.id == queue_item_id,
            PracticeQueueItem.user_id == user_id,
        )
    )
    if item is None:
        raise HTTPException(status_code=404, detail="Practice queue item not found")

    now = datetime.now(timezone.utc)
    easy_streak = update_easy_streak(int(item.easy_streak or 0), rating)
    next_review_at = schedule_next_review(rating, easy_streak, now=now)

    item.last_rating = rating
    item.easy_streak = easy_streak
    item.review_count = int(item.review_count or 0) + 1
    item.next_review_at = next_review_at

    db.add(
        ReviewHistory(
            user_id=user_id,
            queue_item_id=item.id,
            rating=rating,
            direction=item.direction,
            politeness=item.politeness,
            grammar_name=item.grammar_name,
            reviewed_at=now,
        )
    )
    db.commit()
    db.refresh(item)

    return {
        "queue_item_id": item.id,
        "rating": rating,
        "last_rating": rating,
        "easy_streak": easy_streak,
        "review_count": item.review_count,
        "next_review_at": next_review_at,
        "suggest_retire": easy_streak >= EASY_STREAK_RETIRE_THRESHOLD,
    }


def next_practice_card(
    db: Session, user_id: str, exclude_id: int | None = None
) -> PracticeCard:
    settings = get_or_create_settings(db, user_id)
    mode = settings.generation_mode or "auto"

    if mode in {"auto", "queue_only"}:
        pool = list_practice_pool(db, user_id)
        if pool:
            return serve_queued_card(db, user_id, pick_pool_item(pool, exclude_id))
        if mode == "queue_only":
            raise _empty_queue_error(mode)
        if not llm_is_configured():
            raise _empty_queue_error(mode)

    return generate_practice_card(db, user_id)


def _rating_counts(rows: list[ReviewHistory]) -> dict:
    counts = {"easy": 0, "okay": 0, "difficult": 0, "total": len(rows)}
    for row in rows:
        if row.rating in counts:
            counts[row.rating] += 1
    return counts


def _bucket_stats(
    rows: list[ReviewHistory],
    key_fn,
    label_fn,
    *,
    include_empty: list[tuple[str, str]] | None = None,
) -> list[dict]:
    grouped: dict[str, list[ReviewHistory]] = defaultdict(list)
    labels: dict[str, str] = {}
    for row in rows:
        key = key_fn(row)
        if not key:
            continue
        grouped[key].append(row)
        labels[key] = label_fn(row, key)

    keys = list(grouped.keys())
    if include_empty:
        for key, label in include_empty:
            labels.setdefault(key, label)
            if key not in keys:
                keys.append(key)

    buckets: list[dict] = []
    for key in keys:
        group = grouped.get(key, [])
        easy = sum(1 for row in group if row.rating == "easy")
        okay = sum(1 for row in group if row.rating == "okay")
        difficult = sum(1 for row in group if row.rating == "difficult")
        reviews = len(group)
        buckets.append(
            {
                "key": key,
                "label": labels[key],
                "reviews": reviews,
                "easy": easy,
                "okay": okay,
                "difficult": difficult,
                "difficult_rate": (difficult / reviews) if reviews else 0.0,
            }
        )
    buckets.sort(key=lambda bucket: (-bucket["difficult_rate"], -bucket["difficult"], bucket["label"]))
    return buckets


def _list_reviews(db: Session, user_id: str) -> list[ReviewHistory]:
    return list(
        db.scalars(
            select(ReviewHistory)
            .where(ReviewHistory.user_id == user_id)
            .order_by(ReviewHistory.reviewed_at.desc(), ReviewHistory.id.desc())
        )
    )


def practice_due_count(db: Session, user_id: str) -> int:
    now = datetime.now(timezone.utc)
    return sum(1 for item in list_practice_pool(db, user_id) if is_due(item, now=now))


def get_practice_stats(db: Session, user_id: str) -> dict:
    rows = _list_reviews(db, user_id)
    now = datetime.now(timezone.utc)
    start_today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    start_week = now - timedelta(days=7)

    def _at(row: ReviewHistory) -> datetime:
        return _aware(row.reviewed_at)

    today_rows = [row for row in rows if _at(row) >= start_today]
    week_rows = [row for row in rows if _at(row) >= start_week]

    direction_labels = {
        "jp_to_en": "JP → EN",
        "en_to_jp": "EN → JP",
    }
    politeness_labels = {
        "plain": "Plain",
        "polite": "Polite",
    }

    return {
        "reviews_today": len(today_rows),
        "reviews_last_7_days": len(week_rows),
        "reviews_all_time": len(rows),
        "ratings": _rating_counts(rows),
        "by_direction": _bucket_stats(
            rows,
            lambda row: row.direction,
            lambda _row, key: direction_labels.get(key, key),
            include_empty=[("jp_to_en", "JP → EN"), ("en_to_jp", "EN → JP")],
        ),
        "by_politeness": _bucket_stats(
            rows,
            lambda row: row.politeness,
            lambda _row, key: politeness_labels.get(key, key),
            include_empty=[("plain", "Plain"), ("polite", "Polite")],
        ),
        "by_grammar": _bucket_stats(
            rows,
            lambda row: (row.grammar_name or "").strip(),
            lambda row, key: key or (row.grammar_name or "Unknown"),
        ),
        "pool_count": practice_pool_count(db, user_id),
        "due_count": practice_due_count(db, user_id),
    }


def _weak_spot_items(buckets: list[dict], *, limit: int = 5) -> list[dict]:
    ranked = [
        bucket
        for bucket in buckets
        if bucket["reviews"] > 0 and (bucket["difficult"] > 0 or bucket["difficult_rate"] > 0)
    ]
    ranked.sort(key=lambda bucket: (-bucket["difficult_rate"], -bucket["difficult"], -bucket["reviews"]))
    return [
        {
            "key": bucket["key"],
            "label": bucket["label"],
            "reviews": bucket["reviews"],
            "difficult": bucket["difficult"],
            "difficult_rate": round(bucket["difficult_rate"], 3),
        }
        for bucket in ranked[:limit]
    ]


def upsert_agent_words(db: Session, user_id: str, words: list[AgentWordIn]) -> dict:
    added = 0
    updated = 0
    saved: list[Word] = []
    for item in words:
        existing = db.scalar(
            select(Word).where(Word.user_id == user_id, Word.surface == item.term)
        )
        if existing:
            existing.reading = item.reading
            existing.meaning = item.meaning
            existing.pos = item.part_of_speech
            existing.updated_at = utcnow()
            saved.append(existing)
            updated += 1
        else:
            word = Word(
                user_id=user_id,
                surface=item.term,
                reading=item.reading,
                meaning=item.meaning,
                pos=item.part_of_speech,
            )
            db.add(word)
            saved.append(word)
            added += 1
    db.commit()
    for word in saved:
        db.refresh(word)
    return {"added": added, "updated": updated, "words": saved}


def agent_context(db: Session, user_id: str) -> dict:
    words = list(db.scalars(select(Word).where(Word.user_id == user_id)))
    ranked = sorted(
        words,
        key=lambda word: (
            word.last_practiced_at is not None,
            _aware(word.last_practiced_at),
            word.practice_count,
            word.id,
        ),
    )
    grammar = [point for point in list_grammar(db, user_id) if point.active]
    settings = get_or_create_settings(db, user_id)
    stats = get_practice_stats(db, user_id)
    return {
        "vocabulary": [
            {
                "id": word.id,
                "term": word.surface,
                "reading": word.reading,
                "meaning": word.meaning,
                "part_of_speech": word.pos,
                "practice_count": word.practice_count,
                "last_practiced_at": word.last_practiced_at,
            }
            for word in ranked
        ],
        "active_grammar": grammar,
        "settings": {
            "direction_mode": settings.direction_mode,
            "politeness_style": settings.politeness_style,
            "new_words_min": settings.new_words_min,
            "new_words_max": settings.new_words_max,
            "generation_mode": settings.generation_mode or "auto",
        },
        "queue_count": practice_pool_count(db, user_id),
        "review_stats": {
            "reviews_today": stats["reviews_today"],
            "reviews_last_7_days": stats["reviews_last_7_days"],
            "reviews_all_time": stats["reviews_all_time"],
            "ratings": stats["ratings"],
        },
        "weak_spots": {
            "grammar": _weak_spot_items(stats["by_grammar"]),
            "directions": _weak_spot_items(stats["by_direction"]),
            "politeness": _weak_spot_items(stats["by_politeness"]),
        },
        "batch_schema": QUEUE_BATCH_SCHEMA,
        "example_payload": QUEUE_EXAMPLE_PAYLOAD,
    }


def generate_practice_card(db: Session, user_id: str) -> PracticeCard:
    words = list(db.scalars(select(Word).where(Word.user_id == user_id)))
    if not words:
        raise HTTPException(
            status_code=400,
            detail="Add some words first, or load the sample word list.",
        )

    settings = get_or_create_settings(db, user_id)
    grammar_points = list(db.scalars(select(GrammarPoint).where(GrammarPoint.user_id == user_id)))
    focus = pick_focus_words(words)
    grammar = pick_grammar(grammar_points)
    direction = pick_direction(settings.direction_mode, settings.last_direction)
    politeness = pick_politeness(settings.politeness_style)
    new_count = pick_new_word_count(settings.new_words_min, settings.new_words_max)

    client = get_llm_client(settings.llm_model_override or get_settings().llm_model)
    grammar_payload = None
    if grammar is not None:
        grammar_payload = {
            "name": grammar.name,
            "pattern": grammar.pattern,
            "notes": grammar.notes,
            "example": grammar.example,
        }
    try:
        generated = client.generate_sentence(
            known_words=[_word_dict(word) for word in words],
            focus_words=[_word_dict(word) for word in focus],
            grammar=grammar_payload,
            politeness=politeness,
            new_word_count=new_count,
        )
    except LLMError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    known_surfaces = {word.surface for word in words}
    used = set(generated.used_word_surfaces) | {word.surface for word in focus}
    used &= known_surfaces
    if not used:
        used = {word.surface for word in focus}
    _mark_practiced_words(db, user_id, used)

    if grammar is not None:
        grammar.practice_count += 1
        grammar.last_practiced_at = datetime.now(timezone.utc)

    settings.last_direction = direction
    db.commit()

    tokens = generated.tokens
    new_words = [
        token
        for token in tokens
        if token.is_new and (token.dict_form or token.surface) not in known_surfaces
    ]
    unique_new: list[SentenceToken] = []
    seen_new: set[str] = set()
    for token in new_words:
        key = token.dict_form or token.surface
        if key in seen_new:
            continue
        seen_new.add(key)
        unique_new.append(token)

    return PracticeCard(
        id=f"card-{int(datetime.now(timezone.utc).timestamp() * 1000)}",
        direction=direction,
        politeness=generated.politeness if generated.politeness in {"plain", "polite"} else politeness,  # type: ignore[arg-type]
        japanese=generated.japanese,
        english=generated.english,
        tokens=tokens,
        new_words=unique_new,
        grammar_id=grammar.id if grammar else None,
        grammar_name=grammar.name if grammar else generated.grammar_name,
        grammar_pattern=grammar.pattern if grammar else generated.grammar_pattern,
        note=generated.note,
        focus_words=[word.surface for word in focus],
    )


def list_api_tokens(db: Session, user_id: str) -> list[UserApiToken]:
    return list(
        db.scalars(
            select(UserApiToken)
            .where(UserApiToken.user_id == user_id, UserApiToken.revoked_at.is_(None))
            .order_by(UserApiToken.created_at.desc(), UserApiToken.id.desc())
        )
    )


def create_api_token(db: Session, user_id: str, name: str) -> tuple[UserApiToken, str]:
    label = name.strip()
    if not label:
        raise HTTPException(status_code=400, detail="Token name is required")
    raw = generate_api_token()
    row = UserApiToken(
        user_id=user_id,
        name=label,
        token_prefix=token_display_prefix(raw),
        token_hash=hash_api_token(raw),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row, raw


def revoke_api_token(db: Session, user_id: str, token_id: int) -> None:
    row = db.scalar(
        select(UserApiToken).where(
            UserApiToken.id == token_id,
            UserApiToken.user_id == user_id,
            UserApiToken.revoked_at.is_(None),
        )
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Token not found")
    row.revoked_at = utcnow()
    db.commit()
