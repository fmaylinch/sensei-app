from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.auth import CurrentUser, get_current_user
from app.database import get_db
from app.schemas import AgentContextOut, AgentWordsIn, AgentWordsResult, WordOut
from app.services import agent_context, upsert_agent_words

router = APIRouter(prefix="/api/agent", tags=["agent"])


@router.get("/context", response_model=AgentContextOut)
def get_context(
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
) -> AgentContextOut:
    return AgentContextOut.model_validate(agent_context(db, user.id))


@router.post("/words", response_model=AgentWordsResult)
def post_words(
    payload: AgentWordsIn,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
) -> AgentWordsResult:
    result = upsert_agent_words(db, user.id, payload.words)
    return AgentWordsResult(
        added=result["added"],
        updated=result["updated"],
        words=[WordOut.model_validate(word) for word in result["words"]],
    )
