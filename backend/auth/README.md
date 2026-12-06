# backend/auth

Session cookie authentication and user credential management for AgroBotics.

## Public Interface

- `SESSION_COOKIE_NAME`: Cookie name (`agrobotics_session`) used for signed session tokens.
- `AuthConfig`: Configuration dataclass for operator credentials, HMAC signing secret, cookie flags, TTL, registration toggle, and user store path.
- `AuthService`:
  - `authenticate(username, password) -> bool`
  - `register(username, password) -> None`
  - `create_session_token(username) -> str`
  - `verify_session_token(token) -> str | None`
  - `load_config_from_env() -> AuthConfig` (class method)

## Non-Goals

- Does not own HTTP routing, FastAPI dependencies, or RBAC roles.
- Never accepts blank or hardcoded default operator passwords.

## Dependencies

- Python standard library only (`hashlib`, `hmac`, `json`, `os`, `secrets`, `time`, `base64`, `pathlib`, `threading`).
