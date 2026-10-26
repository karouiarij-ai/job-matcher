"""Account routes (register, sign in, sign out, current user) and the
dependencies that protect the other routes.

The session travels in an HttpOnly cookie set by these routes; the Angular
app never handles the token itself. See app/accounts.py for the security
choices.
"""
from fastapi import APIRouter, Cookie, Depends, HTTPException, Response
from psycopg.errors import UniqueViolation

from app import accounts
from app.accounts import COOKIE_NAME, SESSION_DAYS, USER_COLUMNS, User
from app.config import settings
from app.db import get_conn
from app.schemas import LoginIn, RegisterIn, UserOut, UserUpdate

router = APIRouter(prefix="/auth", tags=["auth"])

WRONG = "Wrong email or password"


# ---------------------------------------------------------------- dependencies

def current_user(km_session: str | None = Cookie(default=None), conn=Depends(get_conn)) -> User | None:
    """The signed-in user, or None."""
    user = accounts.user_for_token(conn, km_session)
    conn.commit()                     # last_seen_at
    return user


def require_user(user: User | None = Depends(current_user)) -> User:
    if user is None:
        raise HTTPException(401, "Sign in first")
    return user


def require_admin_user(user: User = Depends(require_user)) -> User:
    if not user.is_admin:
        raise HTTPException(403, "Admin accounts only")
    return user


# ---------------------------------------------------------------- cookie

def set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(COOKIE_NAME, token, max_age=SESSION_DAYS * 86_400, path="/",
                        httponly=True, samesite="lax", secure=settings.cookie_secure)


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(COOKIE_NAME, path="/", httponly=True, samesite="lax",
                           secure=settings.cookie_secure)


def user_out(user: User) -> UserOut:
    return UserOut(id=user.id, email=user.email, role=user.role, language=user.language,
                   created_at=user.created_at)


# ---------------------------------------------------------------- routes

@router.post("/register", status_code=201, response_model=UserOut,
             responses={409: {"description": "An account already uses this email"},
                        422: {"description": "Invalid email or password"}})
def register(body: RegisterIn, response: Response, conn=Depends(get_conn)):
    """Create a candidate account and sign in. Admin accounts are made from
    the command line (scripts/create_user.py), never through the API."""
    email = accounts.normalize_email(body.email)
    problem = accounts.email_problem(email) or accounts.password_problem(body.password, email)
    if problem:
        raise HTTPException(422, problem)
    try:
        row = conn.execute(
            f"INSERT INTO users (email, password_hash, language) VALUES (%s, %s, %s) "
            f"RETURNING {USER_COLUMNS}",
            (email, accounts.hash_password(body.password), body.language)).fetchone()
    except UniqueViolation:
        conn.rollback()
        # Saying so reveals that the address has an account. It is the usual
        # trade-off of a sign-up form without email confirmation: the
        # alternative leaves the person unable to tell why nothing happened.
        raise HTTPException(409, "An account already uses this email. Sign in instead.")
    user = User(*row)
    set_session_cookie(response, accounts.create_session(conn, user.id))
    conn.commit()
    return user_out(user)


@router.post("/login", response_model=UserOut,
             responses={401: {"description": WRONG},
                        429: {"description": "Too many failed attempts"}})
def login(body: LoginIn, response: Response, conn=Depends(get_conn)):
    email = accounts.normalize_email(body.email)
    wait = accounts.throttle.retry_after(email)
    if wait:
        raise HTTPException(429, f"Too many failed attempts. Try again in {(wait + 59) // 60} min.",
                            headers={"Retry-After": str(wait)})
    row = conn.execute(f"SELECT {USER_COLUMNS}, password_hash FROM users WHERE lower(email) = %s",
                       (email,)).fetchone()
    stored = row[-1] if row else None
    if not accounts.verify_password(stored, body.password):
        accounts.throttle.failed(email)
        raise HTTPException(401, WRONG)
    accounts.throttle.succeeded(email)
    user = User(*row[:-1])
    if accounts.needs_rehash(stored):
        conn.execute("UPDATE users SET password_hash = %s WHERE id = %s",
                     (accounts.hash_password(body.password), user.id))
    set_session_cookie(response, accounts.create_session(conn, user.id))
    conn.commit()
    return user_out(user)


@router.post("/logout", status_code=204)
def logout(response: Response, km_session: str | None = Cookie(default=None), conn=Depends(get_conn)):
    """End this session. Always succeeds, even when already signed out."""
    accounts.end_session(conn, km_session)
    conn.commit()
    clear_session_cookie(response)
    response.status_code = 204
    return response


@router.get("/me", response_model=UserOut, responses={401: {"description": "Not signed in"}})
def me(user: User = Depends(require_user)):
    return user_out(user)


@router.patch("/me", response_model=UserOut, responses={401: {"description": "Not signed in"}})
def update_me(body: UserUpdate, user: User = Depends(require_user), conn=Depends(get_conn)):
    """Change the interface language (null: follow the browser)."""
    row = conn.execute(f"UPDATE users SET language = %s WHERE id = %s RETURNING {USER_COLUMNS}",
                       (body.language, user.id)).fetchone()
    conn.commit()
    return user_out(User(*row))
