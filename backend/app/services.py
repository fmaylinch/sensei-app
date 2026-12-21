from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.llm import LLMError, get_llm_client
from app.models import AppSettings, GrammarPoint, Word, utcnow
from app.schemas import (
    GrammarCreate,
    GrammarUpdate,
    PracticeCard,
    SentenceToken,
    SettingsUpdate,
    WordCreate,
    WordUpdate,
)
from app.seed_data import SAMPLE_GRAMMAR, SAMPLE_WORDS
from app.selection import (
    pick_direction,
    pick_focus_words,
    pick_grammar,
    pick_new_word_count,
    pick_politeness,
)
from app.textutil import clamp_new_word_range, parse_word_list
from app.config import get_settings


def get_or_create_settings(db: Session) -> AppSettings:
    row = db.get(AppSettings, 1)
    if row is None:
        row = AppSettings(id=1)
        db.add(row)
        db.commit()
        db.refresh(row)
    return row


def settings_payload(db: Session) -> dict:
    row = get_or_create_settings(db)
    env_model = get_settings().llm_model
    override = row.llm_model_override
    return {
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
    }


def update_settings(db: Session, payload: SettingsUpdate) -> dict:
    row = get_or_create_settings(db)
    data = payload.model_dump(exclude_unset=True)
    for key, value in data.items():
        setattr(row, key, value)
    lo, hi = clamp_new_word_range(row.new_words_min, row.new_words_max)
    row.new_words_min = lo
    row.new_words_max = hi
    row.updated_at = utcnow()
    db.commit()
    db.refresh(row)
    return settings_payload(db)


def list_words(db: Session, query: str | None = None) -> list[Word]:
    stmt = select(Word).order_by(Word.created_at.desc(), Word.id.desc())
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


def _existing_surfaces(db: Session) -> set[str]:
    return set(db.scalars(select(Word.surface)))


def add_complete_word(db: Session, payload: WordCreate) -> Word:
    surface = (payload.surface or "").strip()
    if not surface:
        raise HTTPException(status_code=400, detail="surface is required")
    existing = db.scalar(select(Word).where(Word.surface == surface))
    if existing:
        return existing
    word = Word(
        surface=surface,
        reading=(payload.reading or "").strip(),
        meaning=(payload.meaning or "").strip(),
        pos=(payload.pos or "").strip(),
    )
    db.add(word)
    db.commit()
    db.refresh(word)
    return word


def import_words(db: Session, text: str) -> tuple[list[Word], list[str]]:
    parsed = parse_word_list(text)
    if not parsed:
        raise HTTPException(status_code=400, detail="Paste at least one Japanese word")

    existing = _existing_surfaces(db)
    skipped = [item for item in parsed if item in existing]
    pending = [item for item in parsed if item not in existing]
    if not pending:
        return [], skipped or parsed

    settings = get_or_create_settings(db)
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


def create_words(db: Session, payload: WordCreate) -> dict:
    if payload.text:
        added, skipped = import_words(db, payload.text)
        if added:
            message = f"Added {len(added)} word{'s' if len(added) != 1 else ''} with auto-filled reading and meaning."
        else:
            message = "Those words are already in your list."
        return {"added": added, "skipped": skipped, "message": message}

    if payload.surface and payload.reading and payload.meaning:
        word = add_complete_word(db, payload)
        return {
            "added": [word],
            "skipped": [],
            "message": "Saved word.",
        }

    if payload.surface:
        added, skipped = import_words(db, payload.surface)
        message = (
            f"Added {len(added)} word{'s' if len(added) != 1 else ''} with auto-filled reading and meaning."
            if added
            else "Those words are already in your list."
        )
        return {"added": added, "skipped": skipped, "message": message}

    raise HTTPException(status_code=400, detail="Provide text or a word surface")


def update_word(db: Session, word_id: int, payload: WordUpdate) -> Word:
    word = db.get(Word, word_id)
    if word is None:
        raise HTTPException(status_code=404, detail="Word not found")
    data = payload.model_dump(exclude_unset=True)
    if "surface" in data and data["surface"]:
        surface = data["surface"].strip()
        clash = db.scalar(select(Word).where(Word.surface == surface, Word.id != word_id))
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


def delete_word(db: Session, word_id: int) -> None:
    word = db.get(Word, word_id)
    if word is None:
        raise HTTPException(status_code=404, detail="Word not found")
    db.delete(word)
    db.commit()


def list_grammar(db: Session) -> list[GrammarPoint]:
    return list(db.scalars(select(GrammarPoint).order_by(GrammarPoint.created_at.desc(), GrammarPoint.id.desc())))


def create_grammar(db: Session, payload: GrammarCreate) -> GrammarPoint:
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Grammar name is required")
    existing = db.scalar(select(GrammarPoint).where(GrammarPoint.name == name))
    if existing:
        raise HTTPException(status_code=409, detail="That grammar point is already in your list")
    point = GrammarPoint(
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


def update_grammar(db: Session, grammar_id: int, payload: GrammarUpdate) -> GrammarPoint:
    point = db.get(GrammarPoint, grammar_id)
    if point is None:
        raise HTTPException(status_code=404, detail="Grammar point not found")
    data = payload.model_dump(exclude_unset=True)
    if "name" in data and data["name"]:
        name = data["name"].strip()
        clash = db.scalar(
            select(GrammarPoint).where(GrammarPoint.name == name, GrammarPoint.id != grammar_id)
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


def delete_grammar(db: Session, grammar_id: int) -> None:
    point = db.get(GrammarPoint, grammar_id)
    if point is None:
        raise HTTPException(status_code=404, detail="Grammar point not found")
    db.delete(point)
    db.commit()


def seed_samples(db: Session) -> dict:
    existing_words = _existing_surfaces(db)
    existing_grammar = set(db.scalars(select(GrammarPoint.name)))
    words_added = 0
    grammar_added = 0
    for item in SAMPLE_WORDS:
        if item["surface"] in existing_words:
            continue
        db.add(Word(**item))
        words_added += 1
    for item in SAMPLE_GRAMMAR:
        if item["name"] in existing_grammar:
            continue
        db.add(GrammarPoint(**item))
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


def _mark_practiced_words(db: Session, surfaces: set[str]) -> None:
    if not surfaces:
        return
    now = datetime.now(timezone.utc)
    words = list(db.scalars(select(Word).where(Word.surface.in_(surfaces))))
    for word in words:
        word.practice_count += 1
        word.last_practiced_at = now


def generate_practice_card(db: Session) -> PracticeCard:
    words = list(db.scalars(select(Word)))
    if not words:
        raise HTTPException(
            status_code=400,
            detail="Add some words first, or load the sample word list.",
        )

    settings = get_or_create_settings(db)
    grammar_points = list(db.scalars(select(GrammarPoint)))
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
    _mark_practiced_words(db, used)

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
    # Deduplicate new-word pills by dictionary form.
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
