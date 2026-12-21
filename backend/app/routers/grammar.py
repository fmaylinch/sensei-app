from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.auth import CurrentUser, get_current_user
from app.database import get_db
from app.schemas import GrammarCreate, GrammarOut, GrammarUpdate
from app.services import create_grammar, delete_grammar, list_grammar, update_grammar

router = APIRouter(prefix="/api/grammar", tags=["grammar"])


@router.get("", response_model=list[GrammarOut])
def get_grammar(
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
) -> list[GrammarOut]:
    return [GrammarOut.model_validate(point) for point in list_grammar(db, user.id)]


@router.post("", response_model=GrammarOut)
def post_grammar(
    payload: GrammarCreate,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
) -> GrammarOut:
    return GrammarOut.model_validate(create_grammar(db, user.id, payload))


@router.patch("/{grammar_id}", response_model=GrammarOut)
def patch_grammar(
    grammar_id: int,
    payload: GrammarUpdate,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
) -> GrammarOut:
    return GrammarOut.model_validate(update_grammar(db, user.id, grammar_id, payload))


@router.delete("/{grammar_id}")
def remove_grammar(
    grammar_id: int,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
) -> dict[str, bool]:
    delete_grammar(db, user.id, grammar_id)
    return {"ok": True}
