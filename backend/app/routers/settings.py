from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.auth import CurrentUser, get_current_user
from app.database import get_db
from app.schemas import SettingsOut, SettingsUpdate
from app.services import settings_payload, update_settings

router = APIRouter(prefix="/api/settings", tags=["settings"])


@router.get("", response_model=SettingsOut)
def get_settings_route(
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
) -> SettingsOut:
    return SettingsOut.model_validate(settings_payload(db, user.id))


@router.put("", response_model=SettingsOut)
def put_settings(
    payload: SettingsUpdate,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
) -> SettingsOut:
    # Agents must not rewrite instructions that may later include a fresh token.
    if "prompt_templates" in payload.model_fields_set and user.auth_method == "api_token":
        raise HTTPException(status_code=403, detail="Editing prompts requires a signed-in session")
    return SettingsOut.model_validate(update_settings(db, user.id, payload))
