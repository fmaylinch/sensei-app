from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas import PracticeCard
from app.services import generate_practice_card

router = APIRouter(prefix="/api/practice", tags=["practice"])


@router.post("/next", response_model=PracticeCard)
def next_sentence(db: Session = Depends(get_db)) -> PracticeCard:
    return generate_practice_card(db)
