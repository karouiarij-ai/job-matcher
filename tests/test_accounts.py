"""Accounts (app/accounts.py, app/routers/auth.py).

The rules always run. The route tests need a database: set TEST_DATABASE_URL
(the project's DATABASE_URL works). They run in a temporary schema holding
migrations 14 and 15 and a minimal candidates table, through a small app with
the auth and candidate routers, so the embedding models are not loaded.
"""
import os
import uuid
from pathlib import Path

import pytest

from app import accounts
from app.accounts import Throttle

URL = os.environ.get("TEST_DATABASE_URL")
INIT = Path(__file__).resolve().parents[1] / "db" / "init"

# The candidates columns the routes read (db/init/05, 07 and 10).
CANDIDATES = """
CREATE TABLE candidates (
    id BIGSERIAL PRIMARY KEY, cv_key TEXT NOT NULL UNIQUE, source TEXT NOT NULL DEFAULT 'upload',
    status TEXT NOT NULL DEFAULT 'ready', stage TEXT, error TEXT, title TEXT, language TEXT,
    location TEXT, years_of_experience REAL, skills JSONB NOT NULL DEFAULT '[]',
    language_codes JSONB NOT NULL DEFAULT '[]', profile JSONB NOT NULL DEFAULT '{}')
"""


# ---------------------------------------------------------------- rules

def test_email_rules():
    assert accounts.normalize_email("  Arij@Example.TN ") == "arij@example.tn"
    assert accounts.email_problem("arij@example.tn") is None
    for bad in ["arij", "arij@", "@example.tn", "arij@example", "a b@example.tn", "x" * 250 + "@a.tn"]:
        assert accounts.email_problem(bad), bad


def test_password_rules():
    assert accounts.password_problem("long enough", "a@b.tn") is None
    assert accounts.password_problem("short", "a@b.tn") == "Use at least 8 characters"
    assert accounts.password_problem("x" * 129, "a@b.tn") == "Use at most 128 characters"
    assert accounts.password_problem("arij@example.tn", "arij@example.tn")


def test_passwords_are_hashed_with_argon2id_and_a_salt():
    h1, h2 = accounts.hash_password("correct horse"), accounts.hash_password("correct horse")
    assert h1.startswith("$argon2id$") and h1 != h2            # a fresh salt each time
    assert accounts.verify_password(h1, "correct horse")
    assert not accounts.verify_password(h1, "wrong horse")
    assert not accounts.verify_password(None, "correct horse")  # unknown email
    assert not accounts.verify_password("not a hash", "x")
    assert not accounts.needs_rehash(h1)


def test_only_the_token_hash_is_stored():
    token = accounts.new_token()
    assert len(token) >= 43                                      # 32 random bytes
    assert accounts.token_hash(token) == accounts.token_hash(token)
    assert accounts.token_hash(token) != token.encode() and len(accounts.token_hash(token)) == 32


def test_throttle_blocks_after_five_failures_for_fifteen_minutes():
    now = [1000.0]
    t = Throttle(limit=5, window_s=900, clock=lambda: now[0])
    for _ in range(4):
        t.failed("a@b.tn")
    assert t.retry_after("a@b.tn") == 0
    t.failed("a@b.tn")
    assert 0 < t.retry_after("a@b.tn") <= 901
    assert t.retry_after("other@b.tn") == 0                      # per address
    now[0] += 901
    assert t.retry_after("a@b.tn") == 0                          # the window slid
    t.failed("a@b.tn")
    t.succeeded("a@b.tn")
    assert t.retry_after("a@b.tn") == 0


# ---------------------------------------------------------------- routes

@pytest.fixture
def client(monkeypatch):
    if not URL:
        pytest.skip("set TEST_DATABASE_URL to run the database tests")
    import psycopg
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.db import get_conn
    from app.routers import auth, candidates

    schema = f"accounts_test_{uuid.uuid4().hex[:8]}"
    with psycopg.connect(URL, autocommit=True) as c:
        c.execute(f"CREATE SCHEMA {schema}")
        c.execute(f"SET search_path TO {schema}")
        c.execute((INIT / "14_accounts.sql").read_text(encoding="utf-8"))
        c.execute(CANDIDATES)
        c.execute((INIT / "15_candidate_owner.sql").read_text(encoding="utf-8"))

    def conn():
        with psycopg.connect(URL, options=f"-c search_path={schema}") as c:
            yield c

    app = FastAPI()
    app.include_router(auth.router)
    app.include_router(candidates.router)

    @app.get("/private")
    def private(user=auth.Depends(auth.require_user)):
        return {"id": user.id}

    @app.get("/admin-only")
    def admin_only(user=auth.Depends(auth.require_admin_user)):
        return {"id": user.id}

    app.dependency_overrides[get_conn] = conn
    monkeypatch.setattr(accounts, "throttle", Throttle())
    try:
        with TestClient(app) as tc:
            tc.schema = schema
            yield tc
    finally:
        with psycopg.connect(URL, autocommit=True) as c:
            c.execute(f"DROP SCHEMA {schema} CASCADE")


def sql(client, query, params=()):
    import psycopg
    with psycopg.connect(URL, options=f"-c search_path={client.schema}", autocommit=True) as c:
        cur = c.execute(query, params)
        return cur.fetchall() if cur.description else None


def test_register_signs_in_with_an_httponly_cookie(client):
    r = client.post("/auth/register", json={"email": " Arij@Example.TN", "password": "s3cret pass"})
    assert r.status_code == 201
    assert r.json()["email"] == "arij@example.tn" and r.json()["role"] == "candidate"
    cookie = r.headers["set-cookie"]
    assert "km_session=" in cookie and "HttpOnly" in cookie and "SameSite=lax" in cookie
    assert client.get("/auth/me").json()["email"] == "arij@example.tn"
    assert client.get("/private").status_code == 200
    stored = sql(client, "SELECT password_hash FROM users")[0][0]
    assert stored.startswith("$argon2id$") and "s3cret" not in stored


def test_register_refuses_a_second_account_for_the_same_address(client):
    assert client.post("/auth/register", json={"email": "a@b.tn", "password": "s3cret pass"}).status_code == 201
    r = client.post("/auth/register", json={"email": "A@B.TN", "password": "other pass"})
    assert r.status_code == 409


def test_register_validates_input(client):
    assert client.post("/auth/register", json={"email": "nope", "password": "s3cret pass"}).status_code == 422
    assert client.post("/auth/register", json={"email": "a@b.tn", "password": "short"}).status_code == 422


def test_login_logout_and_protected_routes(client):
    client.post("/auth/register", json={"email": "a@b.tn", "password": "s3cret pass"})
    client.post("/auth/logout")
    assert client.get("/auth/me").status_code == 401
    assert client.get("/private").status_code == 401

    assert client.post("/auth/login", json={"email": "a@b.tn", "password": "wrong pass"}).status_code == 401
    r = client.post("/auth/login", json={"email": "A@b.tn", "password": "s3cret pass"})
    assert r.status_code == 200 and client.get("/private").status_code == 200
    assert client.get("/admin-only").status_code == 403

    client.post("/auth/logout")
    assert sql(client, "SELECT count(*) FROM sessions")[0][0] == 0      # signing out deletes the session


def test_a_copied_cookie_stops_working_after_sign_out(client):
    client.post("/auth/register", json={"email": "a@b.tn", "password": "s3cret pass"})
    token = client.cookies.get("km_session")
    client.post("/auth/logout")
    client.cookies.set("km_session", token)
    assert client.get("/auth/me").status_code == 401


def test_an_expired_session_is_refused(client):
    client.post("/auth/register", json={"email": "a@b.tn", "password": "s3cret pass"})
    sql(client, "UPDATE sessions SET expires_at = now() - interval '1 minute'")
    assert client.get("/auth/me").status_code == 401


def test_unknown_email_and_wrong_password_look_the_same(client):
    client.post("/auth/register", json={"email": "a@b.tn", "password": "s3cret pass"})
    client.post("/auth/logout")
    wrong = client.post("/auth/login", json={"email": "a@b.tn", "password": "wrong pass"})
    unknown = client.post("/auth/login", json={"email": "nobody@b.tn", "password": "wrong pass"})
    assert (wrong.status_code, wrong.json()) == (unknown.status_code, unknown.json())


def test_sign_in_is_throttled_after_five_failures(client):
    client.post("/auth/register", json={"email": "a@b.tn", "password": "s3cret pass"})
    client.post("/auth/logout")
    for _ in range(5):
        assert client.post("/auth/login", json={"email": "a@b.tn", "password": "guess"}).status_code == 401
    r = client.post("/auth/login", json={"email": "a@b.tn", "password": "s3cret pass"})
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0


def test_admin_role_and_language_preference(client):
    client.post("/auth/register", json={"email": "a@b.tn", "password": "s3cret pass", "language": "fr"})
    assert client.get("/auth/me").json()["language"] == "fr"
    assert client.patch("/auth/me", json={"language": "en"}).json()["language"] == "en"
    assert client.patch("/auth/me", json={"language": "de"}).status_code == 422
    sql(client, "UPDATE users SET role = 'admin'")
    assert client.get("/admin-only").status_code == 200


def test_each_account_reaches_its_own_cvs_only(client):
    client.post("/auth/register", json={"email": "a@b.tn", "password": "s3cret pass"})
    client.post("/auth/logout")
    client.post("/auth/register", json={"email": "c@d.tn", "password": "s3cret pass"})
    (a,), (c,) = sql(client, "SELECT id FROM users ORDER BY id")
    sql(client, "INSERT INTO candidates (cv_key, owner_id, title) VALUES "
                "('up_a1', %s, 'A old'), ('up_a2', %s, 'A new'), ('up_c1', %s, 'C'), "
                "('up_none', NULL, 'Before accounts')", (a, a, c))
    sql(client, "INSERT INTO candidates (cv_key, source, title) VALUES ('cv_test', 'test_set', 'Test')")
    ids = dict(sql(client, "SELECT cv_key, id FROM candidates"))

    # Signed in as C: one CV, and nothing else answers.
    assert [x["title"] for x in client.get("/candidates").json()] == ["C"]
    assert client.get(f"/candidates/{ids['up_c1']}").status_code == 200
    for key in ("up_a1", "up_none", "cv_test"):
        assert client.get(f"/candidates/{ids[key]}").status_code == 404, key
        assert client.get(f"/candidates/{ids[key]}/saved").status_code == 404, key

    # Signed in as A: both CVs, newest first.
    client.post("/auth/logout")
    client.post("/auth/login", json={"email": "a@b.tn", "password": "s3cret pass"})
    assert [x["title"] for x in client.get("/candidates").json()] == ["A new", "A old"]
    assert client.get(f"/candidates/{ids['up_c1']}").status_code == 404

    # Signed out: 401 before anything is looked up.
    client.post("/auth/logout")
    assert client.get("/candidates").status_code == 401
    assert client.get(f"/candidates/{ids['up_a1']}").status_code == 401


def test_deleting_an_account_deletes_its_cvs(client):
    client.post("/auth/register", json={"email": "a@b.tn", "password": "s3cret pass"})
    (a,), = sql(client, "SELECT id FROM users")
    sql(client, "INSERT INTO candidates (cv_key, owner_id) VALUES ('up_a1', %s), ('up_none', NULL)", (a,))
    sql(client, "DELETE FROM users WHERE id = %s", (a,))
    assert sql(client, "SELECT cv_key FROM candidates") == [("up_none",)]
