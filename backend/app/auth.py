from fastapi import Header, HTTPException

from app.config import get_settings


def require_agent_auth(
    authorization: str | None = Header(default=None),
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
) -> None:
    expected = (get_settings().sensei_api_token or "").strip()
    if not expected:
        return

    provided = None
    if authorization and authorization.lower().startswith("bearer "):
        provided = authorization[7:].strip()
    elif x_api_key:
        provided = x_api_key.strip()

    if provided != expected:
        raise HTTPException(status_code=401, detail="Invalid or missing API token")
