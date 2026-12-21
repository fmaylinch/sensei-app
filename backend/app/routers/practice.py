from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.auth import require_agent_auth
from app.database import get_db
from app.schemas import PracticeCard, QueueBatchIn, QueueItemOut, QueueListOut, QueueWriteResult
from app.services import (
    clear_unconsumed_queue,
    enqueue_practice_items,
    list_unconsumed_queue,
    next_practice_card,
)

router = APIRouter(prefix="/api/practice", tags=["practice"])


@router.post("/next", response_model=PracticeCard)
def next_sentence(db: Session = Depends(get_db)) -> PracticeCard:
    return next_practice_card(db)


@router.post("/queue", response_model=QueueWriteResult, dependencies=[Depends(require_agent_auth)])
def post_queue(payload: QueueBatchIn, db: Session = Depends(get_db)) -> QueueWriteResult:
    return QueueWriteResult.model_validate(enqueue_practice_items(db, payload.items))


@router.get("/queue", response_model=QueueListOut, dependencies=[Depends(require_agent_auth)])
def get_queue(db: Session = Depends(get_db)) -> QueueListOut:
    items = list_unconsumed_queue(db)
    return QueueListOut(
        queue_count=len(items),
        items=[QueueItemOut.model_validate(item) for item in items],
    )


@router.delete("/queue", dependencies=[Depends(require_agent_auth)])
def delete_queue(db: Session = Depends(get_db)) -> dict:
    return clear_unconsumed_queue(db)
