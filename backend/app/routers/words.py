from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas import WordCreate, WordImportResult, WordOut, WordUpdate
from app.services import create_words, delete_word, list_words, seed_samples, update_word
from app.schemas import SeedResult

router = APIRouter(prefix="/api/words", tags=["words"])


@router.get("", response_model=list[WordOut])
def get_words(q: str | None = Query(default=None), db: Session = Depends(get_db)) -> list[WordOut]:
    return [WordOut.model_validate(word) for word in list_words(db, q)]


@router.post("", response_model=WordImportResult)
def post_words(payload: WordCreate, db: Session = Depends(get_db)) -> WordImportResult:
    result = create_words(db, payload)
    return WordImportResult(
        added=[WordOut.model_validate(word) for word in result["added"]],
        skipped=result["skipped"],
        message=result["message"],
    )


@router.patch("/{word_id}", response_model=WordOut)
def patch_word(word_id: int, payload: WordUpdate, db: Session = Depends(get_db)) -> WordOut:
    return WordOut.model_validate(update_word(db, word_id, payload))


@router.delete("/{word_id}")
def remove_word(word_id: int, db: Session = Depends(get_db)) -> dict[str, bool]:
    delete_word(db, word_id)
    return {"ok": True}


seed_router = APIRouter(tags=["seed"])


@seed_router.post("/api/seed", response_model=SeedResult)
def post_seed(db: Session = Depends(get_db)) -> SeedResult:
    return SeedResult.model_validate(seed_samples(db))


