"""Access to the admin lab: a shared token in the X-Admin-Token header.

Accounts exist (app/accounts.py, app/routers/auth.py) but do not protect
the candidate routes or the lab yet. The candidate routes never accept
ranking parameters and never show test-set CVs. The admin routes (other models and
fusion methods, the test set, reaction statistics) require the token
defined as ADMIN_TOKEN in .env. Without one, they are disabled.
"""
import hmac

from fastapi import Header, HTTPException

from app.config import settings


def token_matches(given: str | None, expected: str | None) -> bool:
    """Constant-time comparison, so response times do not reveal the token."""
    if not given or not expected:
        return False
    return hmac.compare_digest(given.encode(), expected.encode())


def require_admin(x_admin_token: str | None = Header(default=None)) -> None:
    """FastAPI dependency of every /admin route."""
    if not settings.admin_token:
        raise HTTPException(503, "Admin routes are disabled: set ADMIN_TOKEN in .env")
    if not token_matches(x_admin_token, settings.admin_token):
        raise HTTPException(401, "Missing or wrong X-Admin-Token header")
