"""Minimal local-first staff authentication, RBAC, and token management (stdlib only).

Uses scrypt password hashing with per-user salt, opaque short-lived bearer tokens
stored as SHA-256 hashes, explicit revocation, expiry, and IP login rate limiting.
Never logs plaintext credentials or tokens.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Optional


class StaffRole(str, Enum):
    ADMIN = "admin"
    RESEARCH_STAFF = "research_staff"
    LAB_VERIFIER = "lab_verifier"


@dataclass(frozen=True)
class AuthenticatedStaff:
    staff_id: str
    role: StaffRole
    token_hash: str
    expires_at: float


def hash_password(password: str, salt: Optional[bytes] = None) -> str:
    salt_bytes = salt if salt is not None else secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt_bytes, n=2**14, r=8, p=1, dklen=32)
    return f"{salt_bytes.hex()}:{dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        salt_hex, dk_hex = stored.split(":", 1)
        salt_bytes = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(dk_hex)
        actual = hashlib.scrypt(password.encode("utf-8"), salt=salt_bytes, n=2**14, r=8, p=1, dklen=32)
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class LocalAuthService:
    MAX_LOGIN_ATTEMPTS = 5
    RATE_WINDOW_SECONDS = 60.0
    DEFAULT_TOKEN_TTL_SECONDS = 3600.0

    def __init__(self, users_file: Path, tokens_file: Optional[Path] = None) -> None:
        self.users_file = Path(users_file)
        self.tokens_file = Path(tokens_file) if tokens_file else self.users_file.with_name("tokens.json")
        self._lock = threading.Lock()
        self._failed_attempts: dict[str, list[float]] = {}

    def _load_json(self, path: Path, default: Any) -> Any:
        if not path.exists():
            return default
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return default

    def _save_json(self, path: Path, payload: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        os.replace(tmp, path)

    def create_user(self, staff_id: str, password: str, role: StaffRole) -> dict[str, Any]:
        sid = staff_id.strip()
        if not sid or len(password) < 6:
            raise ValueError("staff_id required and password must be >= 6 characters.")
        with self._lock:
            users = self._load_json(self.users_file, {})
            if sid in users:
                raise ValueError(f"Staff account '{sid}' already exists.")
            users[sid] = {
                "staff_id": sid,
                "password_hash": hash_password(password),
                "role": role.value,
                "active": True,
            }
            self._save_json(self.users_file, users)
            return {"staff_id": sid, "role": role.value, "active": True}

    def _is_rate_limited(self, client_ip: str, now: float) -> bool:
        attempts = [t for t in self._failed_attempts.get(client_ip, []) if now - t < self.RATE_WINDOW_SECONDS]
        self._failed_attempts[client_ip] = attempts
        return len(attempts) >= self.MAX_LOGIN_ATTEMPTS

    def _record_failure(self, client_ip: str, now: float) -> None:
        self._failed_attempts.setdefault(client_ip, []).append(now)

    def login(
        self,
        staff_id: str,
        password: str,
        *,
        client_ip: str = "unknown",
        ttl_seconds: float = DEFAULT_TOKEN_TTL_SECONDS,
        now: Optional[float] = None,
    ) -> tuple[Optional[str], Optional[dict[str, Any]], Optional[str]]:
        ts = time.time() if now is None else now
        with self._lock:
            if self._is_rate_limited(client_ip, ts):
                return None, None, "RATE_LIMITED"
            users = self._load_json(self.users_file, {})
            user = users.get(staff_id.strip())
            if not user or not user.get("active", False) or not verify_password(password, user.get("password_hash", "")):
                self._record_failure(client_ip, ts)
                return None, None, "INVALID_CREDENTIALS"

            self._failed_attempts.pop(client_ip, None)
            raw_token = secrets.token_urlsafe(32)
            tok_hash = _hash_token(raw_token)
            expires_at = ts + ttl_seconds
            tokens = self._load_json(self.tokens_file, {})
            tokens[tok_hash] = {
                "staff_id": user["staff_id"],
                "role": user["role"],
                "issued_at": ts,
                "expires_at": expires_at,
                "revoked": False,
            }
            self._save_json(self.tokens_file, tokens)
            return raw_token, {
                "staff_id": user["staff_id"],
                "role": user["role"],
                "expires_at": expires_at,
            }, None

    def verify_token(self, raw_token: str, *, now: Optional[float] = None) -> Optional[AuthenticatedStaff]:
        if not raw_token:
            return None
        ts = time.time() if now is None else now
        tok_hash = _hash_token(raw_token.strip())
        with self._lock:
            tokens = self._load_json(self.tokens_file, {})
            rec = tokens.get(tok_hash)
            if not rec or rec.get("revoked", False):
                return None
            if float(rec.get("expires_at", 0.0)) <= ts:
                return None
            return AuthenticatedStaff(
                staff_id=rec["staff_id"],
                role=StaffRole(rec["role"]),
                token_hash=tok_hash,
                expires_at=float(rec["expires_at"]),
            )

    def revoke_token(self, raw_token: str) -> bool:
        tok_hash = _hash_token(raw_token.strip())
        with self._lock:
            tokens = self._load_json(self.tokens_file, {})
            if tok_hash not in tokens:
                return False
            tokens[tok_hash]["revoked"] = True
            self._save_json(self.tokens_file, tokens)
            return True
