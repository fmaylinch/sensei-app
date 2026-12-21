from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.auth import CurrentUser, get_session_user
from app.database import get_db
from app.schemas import ApiTokenCreate, ApiTokenCreated, ApiTokenOut
from app.services import create_api_token, list_api_tokens, revoke_api_token

router = APIRouter(prefix="/api/tokens", tags=["tokens"])


@router.get("", response_model=list[ApiTokenOut])
def get_tokens(
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_session_user),
) -> list[ApiTokenOut]:
    return [ApiTokenOut.model_validate(row) for row in list_api_tokens(db, user.id)]


@router.post("", response_model=ApiTokenCreated)
def post_token(
    payload: ApiTokenCreate,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_session_user),
) -> ApiTokenCreated:
    row, raw = create_api_token(db, user.id, payload.name)
    return ApiTokenCreated(
        id=row.id,
        name=row.name,
        token_prefix=row.token_prefix,
        created_at=row.created_at,
        last_used_at=row.last_used_at,
        token=raw,
    )


@router.delete("/{token_id}")
def delete_token(
    token_id: int,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_session_user),
) -> dict[str, bool]:
    revoke_api_token(db, user.id, token_id)
    return {"ok": True}
