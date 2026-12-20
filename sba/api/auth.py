"""Logins with a role + signed bearer tokens (docs/CONTRACTS.md §14). Framework-free, used by sba.api.routes.

- Accounts: role "admin" (every page and the drives API) or "user" (the polished app: Live map, Warn, Road map).
  On AWS (`SBA_LOGIN_PARAM`, e.g. `/sba/login`) the SSM SecureString JSON
  `{"users": [{"username","password","role"}, ...]}`, or the old `{"username","password"}` (= one admin).
  On the laptop `SBA_LOGIN_USERS` (same JSON), else admin `SBA_LOGIN_USER` / `SBA_LOGIN_PASS` (default admin123 /
  admin123) + user user123 / user123, local dev only. Inside Lambda there is no default: a missing parameter means
  login is refused (503), never a built-in password.
- Token: `base64url(JSON {"u": user, "exp": epoch_ms, "r": role})` + "." + `base64url(HMAC-SHA256(secret,
  payload_segment))`, no padding; a token without `r` (made before roles) is an admin's. Secret: SSM `SBA_AUTH_SECRET_PARAM` (e.g. `/sba/auth-secret`) on AWS, else `SBA_AUTH_SECRET`, else random
  per process (tokens then die with the process, fine for local dev). 30-day expiry.
- Every compare (username, password, signature) is constant-time. A malformed token is just "not valid", never a 500.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import secrets
import time

from sba import config

TOKEN_TTL_MS = 30 * 24 * 3600 * 1000
LOCAL_DEFAULT_USER = "admin123"  # local dev default only (contract §14); AWS reads SSM /sba/login
LOCAL_DEFAULT_PASS = "admin123"
LOCAL_USER_USER = "user123"  # local dev default "user" role (the polished app); AWS lists it in SSM /sba/login
LOCAL_USER_PASS = "user123"

_SSM_CACHE: dict[str, str] = {}
_RANDOM_SECRET = secrets.token_bytes(32)


class AuthConfigError(Exception):
    """Login or token signing is not configured (e.g. the SSM parameter is missing on AWS)."""


def _in_lambda() -> bool:
    return bool(config.env("AWS_LAMBDA_FUNCTION_NAME"))


def _ssm(name: str) -> str:
    if name not in _SSM_CACHE:
        import boto3

        ssm = boto3.client("ssm", region_name=config.env("AWS_REGION") or None)
        try:
            _SSM_CACHE[name] = ssm.get_parameter(Name=name, WithDecryption=True)["Parameter"]["Value"]
        except Exception as e:  # noqa: BLE001  (ParameterNotFound, AccessDenied: both mean "not configured")
            raise AuthConfigError(f"cannot read SSM parameter {name}: {type(e).__name__}") from None
    return _SSM_CACHE[name]


def reset_cache() -> None:
    _SSM_CACHE.clear()


ROLES = ("admin", "user")


def _accounts_from_json(raw: str, where: str) -> list[dict]:
    """`{"users": [{"username","password","role"}, ...]}`, or the old single `{"username","password"}` (= one admin)."""
    try:
        obj = json.loads(raw)
        rows = obj["users"] if isinstance(obj, dict) and "users" in obj else [{**obj, "role": "admin"}]
        out = [{"username": str(r["username"]), "password": str(r["password"]), "role": str(r.get("role", "admin"))}
               for r in rows]
    except (ValueError, KeyError, TypeError, AttributeError):
        raise AuthConfigError(f"{where} must be JSON {{\"users\": [{{\"username\", \"password\", \"role\"}}]}} "
                              f"or {{\"username\", \"password\"}}") from None
    if not out:
        raise AuthConfigError(f"{where} lists no accounts")
    for a in out:
        if not a["username"] or not a["password"]:
            raise AuthConfigError(f"{where} has an empty username or password")
        if a["role"] not in ROLES:
            raise AuthConfigError(f"{where} has an unknown role (must be one of {list(ROLES)})")
    return out


def accounts() -> list[dict]:
    """Every login: `[{"username", "password", "role"}]`, role "admin" or "user"."""
    param = config.env("SBA_LOGIN_PARAM")
    if param:
        return _accounts_from_json(_ssm(param), f"SSM parameter {param}")
    if _in_lambda():
        raise AuthConfigError("SBA_LOGIN_PARAM is not set on this Lambda")
    raw = config.env("SBA_LOGIN_USERS")
    if raw:
        return _accounts_from_json(raw, "SBA_LOGIN_USERS")
    return [{"username": config.env("SBA_LOGIN_USER", LOCAL_DEFAULT_USER),
             "password": config.env("SBA_LOGIN_PASS", LOCAL_DEFAULT_PASS), "role": "admin"},
            {"username": LOCAL_USER_USER, "password": LOCAL_USER_PASS, "role": "user"}]


def credentials() -> tuple[str, str]:
    """The first admin's (username, password); kept for older callers."""
    accs = accounts()
    a = next((a for a in accs if a["role"] == "admin"), accs[0])
    return a["username"], a["password"]


def secret() -> bytes:
    param = config.env("SBA_AUTH_SECRET_PARAM")
    if param:
        s = _ssm(param)
        if not s:
            raise AuthConfigError(f"SSM parameter {param} is empty")
        return s.encode()
    if _in_lambda():
        raise AuthConfigError("SBA_AUTH_SECRET_PARAM is not set on this Lambda")
    s = config.env("SBA_AUTH_SECRET")
    return s.encode() if s else _RANDOM_SECRET


def _b64e(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")


def _b64d(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _sign(payload_seg: str) -> str:
    return _b64e(hmac.new(secret(), payload_seg.encode("ascii"), hashlib.sha256).digest())


def check_login(username, password) -> str | None:
    """The role of the matching account ("admin" | "user"), or None. Every account is compared, in constant time."""
    u = str(username or "").encode()
    pw = str(password or "").encode()
    role = None
    for a in accounts():
        ok_u = hmac.compare_digest(u, a["username"].encode())
        ok_p = hmac.compare_digest(pw, a["password"].encode())
        if ok_u and ok_p and role is None:
            role = a["role"]
    return role


def make_token(user: str, now_ms: int | None = None, ttl_ms: int = TOKEN_TTL_MS, role: str = "admin") -> tuple[str, int]:
    if role not in ROLES:
        raise ValueError(f"unknown role {role!r}")
    now = int(time.time() * 1000) if now_ms is None else int(now_ms)
    exp = now + int(ttl_ms)
    seg = _b64e(json.dumps({"u": user, "exp": exp, "r": role}, separators=(",", ":")).encode())
    return f"{seg}.{_sign(seg)}", exp


def verify_token(token, now_ms: int | None = None) -> str | None:
    """The user name when `token` is well formed, correctly signed and unexpired; else None."""
    c = token_claims(token, now_ms)
    return c["u"] if c else None


def token_claims(token, now_ms: int | None = None) -> dict | None:
    """`{"u": user, "r": role, "exp": ms}` for a valid token, else None. No `r` (tokens made before roles) = admin;
    an `r` that is not a known role = not valid."""
    if not isinstance(token, str) or token.count(".") != 1:
        return None
    seg, sig = token.split(".")
    try:
        seg.encode("ascii")
        sig_b = sig.encode("ascii")
    except UnicodeEncodeError:
        return None
    if not seg or not sig:
        return None
    if not hmac.compare_digest(sig_b, _sign(seg).encode("ascii")):
        return None
    try:
        obj = json.loads(_b64d(seg))
    except (ValueError, binascii.Error):
        return None
    if not isinstance(obj, dict) or not isinstance(obj.get("u"), str) or not isinstance(obj.get("exp"), int):
        return None
    now = int(time.time() * 1000) if now_ms is None else int(now_ms)
    if obj["exp"] <= now:
        return None
    role = obj.get("r", "admin")
    if role not in ROLES:
        return None
    return {"u": obj["u"], "r": role, "exp": obj["exp"]}


def bearer(headers: dict) -> str | None:
    """The raw token from `Authorization: Bearer <token>` (any header-name case), or None."""
    h = {str(k).lower(): v for k, v in (headers or {}).items()}.get("authorization")
    if not isinstance(h, str):
        return None
    parts = h.strip().split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    return parts[1].strip()


def user_from_headers(headers: dict) -> str | None:
    tok = bearer(headers)
    return verify_token(tok) if tok else None


def claims_from_headers(headers: dict) -> dict | None:
    tok = bearer(headers)
    return token_claims(tok) if tok else None
