"""Authentication routes for individual staff login, identity check, and token revocation."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel

from backend.config import DATA_DIR
from backend.services.auth_service import AuthenticatedStaff, LocalAuthService

router = APIRouter(prefix="/api/auth", tags=["Auth"])
_AUTH_SERVICE = LocalAuthService(Path(DATA_DIR) / "auth" / "users.json")


class LoginRequest(BaseModel):
    staff_id: str
    password: str


def _extract_bearer(authorization: Optional[str]) -> Optional[str]:
    if not authorization:
        return None
    parts = authorization.split(" ", 1)
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1].strip()
    return None


def get_current_staff(authorization: Optional[str] = Header(default=None, alias="Authorization")) -> AuthenticatedStaff:
    token = _extract_bearer(authorization)
    if not token:
        raise HTTPException(status_code=401, detail="AUTHENTICATION_REQUIRED")
    staff = _AUTH_SERVICE.verify_token(token)
    if staff is None:
        raise HTTPException(status_code=401, detail="INVALID_OR_EXPIRED_TOKEN")
    return staff


@router.post("/login")
def login(req: LoginRequest, request: Request):
    client_ip = request.client.host if request.client else "unknown"
    token, info, err = _AUTH_SERVICE.login(req.staff_id, req.password, client_ip=client_ip)
    if err == "RATE_LIMITED":
        raise HTTPException(status_code=429, detail="TOO_MANY_LOGIN_ATTEMPTS")
    if err or not token or not info:
        raise HTTPException(status_code=401, detail="INVALID_CREDENTIALS")
    return {"access_token": token, "token_type": "bearer", **info}


@router.post("/logout")
def logout(authorization: Optional[str] = Header(default=None, alias="Authorization")):
    token = _extract_bearer(authorization)
    if not token or not _AUTH_SERVICE.revoke_token(token):
        raise HTTPException(status_code=401, detail="INVALID_OR_EXPIRED_TOKEN")
    return {"status": "revoked"}


@router.get("/me")
def me(authorization: Optional[str] = Header(default=None, alias="Authorization")):
    staff = get_current_staff(authorization)
    return {"staff_id": staff.staff_id, "role": staff.role.value, "expires_at": staff.expires_at}
