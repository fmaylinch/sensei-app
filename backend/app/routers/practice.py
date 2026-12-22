from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.auth import CurrentUser, get_current_user
from app.database import get_db
from app.schemas import PracticeCard, QueueBatchIn, QueueItemOut, QueueListOut, QueueWriteResult
from app.services import (
    clear_practice_pool,
    delete_practice_queue_item,
    enqueue_practice_items,
    list_practice_pool,
    next_practice_card,
)

router = APIRouter(prefix="/api/practice", tags=["practice"])


@router.post("/next", response_model=PracticeCard)
def next_sentence(
    exclude_id: int | None = Query(default=None),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
) -> PracticeCard:
    return next_practice_card(db, user.id, exclude_id=exclude_id)


@router.post("/queue", response_model=QueueWriteResult)
def post_queue(
    payload: QueueBatchIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
) -> QueueWriteResult:
    return QueueWriteResult.model_validate(enqueue_practice_items(db, user.id, payload.items))


@router.get("/queue", response_model=QueueListOut)
def get_queue(
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
) -> QueueListOut:
    items = list_practice_pool(db, user.id)
    return QueueListOut(
        queue_count=len(items),
        items=[QueueItemOut.model_validate(item) for item in items],
    )


@router.delete("/queue")
def delete_queue(
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
) -> dict:
    return clear_practice_pool(db, user.id)


@router.delete("/queue/{item_id}")
def delete_queue_item(
    item_id: int,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
) -> dict:
    return delete_practice_queue_item(db, user.id, item_id)
