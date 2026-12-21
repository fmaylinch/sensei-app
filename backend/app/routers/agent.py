from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.auth import require_agent_auth
from app.database import get_db
from app.schemas import AgentContextOut, AgentWordsIn, AgentWordsResult, WordOut
from app.services import agent_context, upsert_agent_words

router = APIRouter(prefix="/api/agent", tags=["agent"], dependencies=[Depends(require_agent_auth)])


@router.get("/context", response_model=AgentContextOut)
def get_context(db: Session = Depends(get_db)) -> AgentContextOut:
    return AgentContextOut.model_validate(agent_context(db))


@router.post("/words", response_model=AgentWordsResult)
def post_words(payload: AgentWordsIn, db: Session = Depends(get_db)) -> AgentWordsResult:
    result = upsert_agent_words(db, payload.words)
    return AgentWordsResult(
        added=result["added"],
        updated=result["updated"],
        words=[WordOut.model_validate(word) for word in result["words"]],
    )
