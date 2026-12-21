from __future__ import annotations

import base64
import hashlib
import secrets
import threading
import time
from dataclasses import dataclass

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from fastapi import Depends, Header, HTTPException
from jwt import PyJWTError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import LOCAL_USER_ID, UserApiToken, utcnow

TOKEN_PREFIX = "sensei_"
JWKS_TTL_SECONDS = 3600

_jwks_lock = threading.Lock()
_jwks_cache: dict[str, object] = {"url": "", "keys": None, "fetched_at": 0.0}


@dataclass(frozen=True)
class CurrentUser:
    id: str
    email: str | None = None
    name: str | None = None
    auth_method: str = "local"


def hash_api_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_api_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def token_display_prefix(raw_token: str) -> str:
    return raw_token[:12]


def _unauthorized(detail: str = "Invalid or missing credentials") -> HTTPException:
    return HTTPException(status_code=401, detail=detail)


def _extract_bearer(authorization: str | None) -> str | None:
    if authorization and authorization.lower().startswith("bearer "):
        value = authorization[7:].strip()
        return value or None
    return None


def _extract_credential(authorization: str | None, x_api_key: str | None) -> str | None:
    bearer = _extract_bearer(authorization)
    if bearer:
        return bearer
    if x_api_key and x_api_key.strip():
        return x_api_key.strip()
    return None


def _b64url_decode(value: str) -> bytes:
    padding = "=" * ((4 - len(value) % 4) % 4)
    return base64.urlsafe_b64decode(value + padding)


def _ed25519_key_from_jwk(jwk: dict) -> Ed25519PublicKey:
    x = jwk.get("x")
    if not x:
        raise ValueError("JWK is missing x")
    return Ed25519PublicKey.from_public_bytes(_b64url_decode(x))


def fetch_jwks(force_refresh: bool = False) -> dict:
    settings = get_settings()
    url = settings.resolved_jwks_url
    if not url:
        raise _unauthorized("Authentication is not configured")

    now = time.time()
    with _jwks_lock:
        cached_keys = _jwks_cache.get("keys")
        cached_url = _jwks_cache.get("url")
        fetched_at = float(_jwks_cache.get("fetched_at") or 0)
        if (
            not force_refresh
            and cached_keys is not None
            and cached_url == url
            and now - fetched_at < JWKS_TTL_SECONDS
        ):
            return cached_keys  # type: ignore[return-value]

    try:
        response = httpx.get(url, timeout=10.0)
        response.raise_for_status()
        payload = response.json()
    except Exception as exc:  # noqa: BLE001
        raise _unauthorized("Could not verify credentials") from exc

    with _jwks_lock:
        _jwks_cache["url"] = url
        _jwks_cache["keys"] = payload
        _jwks_cache["fetched_at"] = time.time()
    return payload


def _signing_key_for_token(token: str) -> Ed25519PublicKey:
    try:
        header = jwt.get_unverified_header(token)
    except PyJWTError as exc:
        raise _unauthorized() from exc

    kid = header.get("kid")
    jwks = fetch_jwks()
    key = _find_jwk(jwks, kid)
    if key is None:
        jwks = fetch_jwks(force_refresh=True)
        key = _find_jwk(jwks, kid)
    if key is None:
        raise _unauthorized()
    try:
        return _ed25519_key_from_jwk(key)
    except Exception as exc:  # noqa: BLE001
        raise _unauthorized() from exc


def _find_jwk(jwks: dict, kid: str | None) -> dict | None:
    keys = jwks.get("keys") or []
    if kid:
        for jwk in keys:
            if jwk.get("kid") == kid:
                return jwk
        return None
    if len(keys) == 1:
        return keys[0]
    return None


def verify_neon_jwt(token: str) -> dict:
    signing_key = _signing_key_for_token(token)
    settings = get_settings()
    origin = settings.neon_auth_origin
    options = {"require": ["exp", "sub"]}
    decode_kwargs: dict = {
        "key": signing_key,
        "algorithms": ["EdDSA"],
        "options": options,
        "leeway": 30,
    }
    if origin:
        decode_kwargs["issuer"] = origin
        decode_kwargs["audience"] = origin
    try:
        return jwt.decode(token, **decode_kwargs)
    except PyJWTError as exc:
        raise _unauthorized() from exc


def user_from_jwt_payload(payload: dict) -> CurrentUser:
    user_id = str(payload.get("sub") or payload.get("id") or "").strip()
    if not user_id:
        raise _unauthorized()
    email = payload.get("email")
    name = payload.get("name")
    return CurrentUser(
        id=user_id,
        email=str(email) if email else None,
        name=str(name) if name else None,
        auth_method="jwt",
    )


def _user_from_api_token(db: Session, raw_token: str) -> CurrentUser:
    token_hash = hash_api_token(raw_token)
    row = db.scalar(
        select(UserApiToken).where(
            UserApiToken.token_hash == token_hash,
            UserApiToken.revoked_at.is_(None),
        )
    )
    if row is None:
        raise _unauthorized()
    row.last_used_at = utcnow()
    db.commit()
    return CurrentUser(id=row.user_id, auth_method="api_token")


def resolve_current_user(
    db: Session,
    authorization: str | None,
    x_api_key: str | None,
    *,
    allow_api_token: bool = True,
) -> CurrentUser:
    settings = get_settings()
    if not settings.auth_enabled:
        return CurrentUser(id=LOCAL_USER_ID, auth_method="local")

    credential = _extract_credential(authorization, x_api_key)
    if not credential:
        raise _unauthorized()

    if credential.startswith(TOKEN_PREFIX):
        if not allow_api_token:
            raise _unauthorized("This endpoint requires a signed-in session")
        return _user_from_api_token(db, credential)

    payload = verify_neon_jwt(credential)
    return user_from_jwt_payload(payload)


def get_current_user(
    db: Session = Depends(get_db),
    authorization: str | None = Header(default=None),
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
) -> CurrentUser:
    user = resolve_current_user(db, authorization, x_api_key, allow_api_token=True)
    from app.services import claim_legacy_data

    claim_legacy_data(db, user.id)
    return user


def get_session_user(
    db: Session = Depends(get_db),
    authorization: str | None = Header(default=None),
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
) -> CurrentUser:
    user = resolve_current_user(db, authorization, x_api_key, allow_api_token=False)
    from app.services import claim_legacy_data

    claim_legacy_data(db, user.id)
    return user


def reset_jwks_cache() -> None:
    with _jwks_lock:
        _jwks_cache["url"] = ""
        _jwks_cache["keys"] = None
        _jwks_cache["fetched_at"] = 0.0
