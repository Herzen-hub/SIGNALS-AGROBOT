"""Internal session token and scrypt credential service."""

from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import hmac
import json
import logging
import os
from pathlib import Path
import secrets
import threading
import time

logger = logging.getLogger(__name__)

SESSION_COOKIE_NAME = "agrobotics_session"
_SCRYPT_N = 16384
_SCRYPT_R = 8
_SCRYPT_P = 1


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding)


def _hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
    )
    return f"scrypt${_b64url_encode(salt)}${_b64url_encode(digest)}"


def _verify_password(password: str, encoded_hash: str) -> bool:
    try:
        scheme, salt_b64, digest_b64 = encoded_hash.split("$", 2)
        if scheme != "scrypt":
            return False
        salt = _b64url_decode(salt_b64)
        expected = _b64url_decode(digest_b64)
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=_SCRYPT_N,
            r=_SCRYPT_R,
            p=_SCRYPT_P,
        )
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


@dataclass(frozen=True)
class AuthConfig:
    """Configuration for session signing and user verification."""

    admin_user: str
    admin_password: str
    secret_key: str
    session_ttl_s: int = 28800
    cookie_secure: bool = False
    allow_registration: bool = False
    users_file: str = "data/users.json"

    @classmethod
    def from_env(cls) -> "AuthConfig":
        """Build AuthConfig from environment variables without hardcoded passwords."""
        admin_user = os.getenv("AGROBOT_ADMIN_USER", "admin").strip() or "admin"
        admin_password = os.getenv("AGROBOT_ADMIN_PASSWORD", "")
        secret_key = os.getenv("AGROBOT_SECRET_KEY", "")
        if not secret_key:
            secret_key = secrets.token_hex(32)
            logger.warning(
                "AGROBOT_SECRET_KEY is not set; using an ephemeral session key for this process."
            )
        if not admin_password:
            logger.warning(
                "AGROBOT_ADMIN_PASSWORD is not set; env admin login is disabled."
            )
        return cls(
            admin_user=admin_user,
            admin_password=admin_password,
            secret_key=secret_key,
            session_ttl_s=int(os.getenv("AGROBOT_SESSION_TTL_S", "28800")),
            cookie_secure=os.getenv("AGROBOT_COOKIE_SECURE", "false").lower() == "true",
            allow_registration=os.getenv("ALLOW_REGISTRATION", "false").lower() == "true",
            users_file=os.getenv("AGROBOT_USERS_FILE", "data/users.json"),
        )


_PLACEHOLDER_ADMIN_PASSWORD = "replace-with-strong-password"


class AuthService:
    """Manages operator login, scrypt user storage, and signed session cookies."""

    def __init__(self, config: AuthConfig) -> None:
        self.config = config
        self._lock = threading.Lock()
        self._secret_bytes = config.secret_key.encode("utf-8")
        self._users_path = Path(config.users_file)

    def has_configured_login(self) -> bool:
        """Return True if a non-placeholder admin password or registered user exists."""
        admin_pw = self.config.admin_password.strip()
        if admin_pw and admin_pw != _PLACEHOLDER_ADMIN_PASSWORD:
            return True
        return bool(self._load_users())

    def _load_users(self) -> dict[str, str]:
        if not self._users_path.exists():
            return {}
        try:
            raw = json.loads(self._users_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return {str(k): str(v) for k, v in raw.items()}
        except Exception as exc:
            logger.error("Failed reading users store %s: %s", self._users_path, exc)
        return {}

    def _save_users(self, users: dict[str, str]) -> None:
        self._users_path.parent.mkdir(parents=True, exist_ok=True)
        self._users_path.write_text(
            json.dumps(users, indent=2, sort_keys=True),
            encoding="utf-8",
        )

    def authenticate(self, username: str, password: str) -> bool:
        """Verify username and password against env admin or stored scrypt hashes."""
        clean_user = username.strip()
        if not clean_user or not password:
            return False

        if (
            self.config.admin_password
            and hmac.compare_digest(clean_user, self.config.admin_user)
            and hmac.compare_digest(password, self.config.admin_password)
        ):
            return True

        with self._lock:
            users = self._load_users()
        stored_hash = users.get(clean_user)
        if not stored_hash:
            return False
        return _verify_password(password, stored_hash)

    def register(self, username: str, password: str) -> None:
        """Register a new local account when registration is enabled."""
        if not self.config.allow_registration:
            raise PermissionError("Account registration is disabled by server configuration.")

        clean_user = username.strip()
        if not clean_user:
            raise ValueError("Please enter a valid username.")
        if len(password) < 6:
            raise ValueError("Password must be at least 6 characters.")

        with self._lock:
            users = self._load_users()
            if clean_user == self.config.admin_user or clean_user in users:
                raise FileExistsError("Username already exists. Choose another one.")
            users[clean_user] = _hash_password(password)
            self._save_users(users)

    def create_session_token(self, username: str) -> str:
        """Create an HMAC-SHA256 signed token containing subject and expiry."""
        payload = {
            "sub": username,
            "exp": int(time.time()) + self.config.session_ttl_s,
        }
        payload_b64 = _b64url_encode(
            json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        )
        sig = hmac.new(self._secret_bytes, payload_b64.encode("ascii"), hashlib.sha256).digest()
        return f"{payload_b64}.{_b64url_encode(sig)}"

    def verify_session_token(self, token: str | None) -> str | None:
        """Validate signature and expiration, returning the username or None."""
        if not token or "." not in token:
            return None
        try:
            payload_b64, sig_b64 = token.split(".", 1)
            expected_sig = hmac.new(
                self._secret_bytes, payload_b64.encode("ascii"), hashlib.sha256
            ).digest()
            actual_sig = _b64url_decode(sig_b64)
            if not hmac.compare_digest(actual_sig, expected_sig):
                return None
            payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
            if int(payload.get("exp", 0)) < int(time.time()):
                return None
            sub = payload.get("sub")
            return str(sub) if sub else None
        except Exception:
            return None
