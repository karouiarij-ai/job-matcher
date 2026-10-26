"""Check who can reach what, against a running API and the real database.

The API must be running (uvicorn app.main:app, in another window). The script
signs in with your admin account, registers a temporary candidate account,
and checks that:

1. without signing in, candidate and admin routes answer 401;
2. a new account sees no CV, and every CV that is not its own answers 404:
   a test-set CV, a CV uploaded before accounts existed, and the admin's CVs;
3. a candidate account cannot open the lab (403), an admin account can;
4. signing out ends the session, and the old cookie no longer works.

The temporary account is deleted at the end (with anything attached to it).

Usage (from the backend folder):
    python -m scripts.check_access --email you@example.com
"""
import argparse
import secrets
import sys

import psycopg
import requests


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--email", required=True, help="your admin account")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    from app.config import settings
    from scripts.api_session import connect, sign_in
    url = args.url
    admin = connect(url)
    sign_in(admin, url, args.email, admin=True)
    anonymous = requests.Session()
    anonymous.trust_env = False

    everyone = admin.get(f"{url}/admin/candidates", timeout=30).json()
    test_cv = next(c["id"] for c in everyone if c["source"] == "test_set")
    admins_cvs = [c["id"] for c in admin.get(f"{url}/candidates", timeout=30).json()]
    with psycopg.connect(settings.database_url) as conn:
        unowned = conn.execute("SELECT id FROM candidates WHERE source = 'upload' AND owner_id IS NULL "
                               "ORDER BY id LIMIT 1").fetchone()

    checks: list[tuple[str, bool]] = []

    def check(name: str, status: int, expected: int) -> None:
        checks.append((f"{name}: {status}", status == expected))

    # 1. Not signed in
    check("not signed in, list of CVs (401)", anonymous.get(f"{url}/candidates", timeout=30).status_code, 401)
    check("not signed in, a CV (401)", anonymous.get(f"{url}/candidates/{test_cv}", timeout=30).status_code, 401)
    check("not signed in, the lab (401)", anonymous.get(f"{url}/admin/config", timeout=30).status_code, 401)

    # 2. A new candidate account
    email = f"check-{secrets.token_hex(4)}@example.invalid"
    other = requests.Session()
    other.trust_env = False
    resp = other.post(f"{url}/auth/register", json={"email": email, "password": secrets.token_urlsafe(12)},
                      timeout=30)
    if resp.status_code != 201:
        raise SystemExit(f"Could not create the temporary account ({resp.status_code}): restart uvicorn "
                         "after git pull, and apply db/init/15_candidate_owner.sql.")
    try:
        mine = other.get(f"{url}/candidates", timeout=30)
        checks.append((f"new account sees no CV: {mine.json()}", mine.status_code == 200 and mine.json() == []))
        check("another account, test-set CV (404)", other.get(f"{url}/candidates/{test_cv}", timeout=30).status_code, 404)
        check("another account, its recommendations (404)",
              other.get(f"{url}/candidates/{test_cv}/recommendations", timeout=60).status_code, 404)
        if unowned:
            check(f"another account, CV {unowned[0]} uploaded before accounts (404)",
                  other.get(f"{url}/candidates/{unowned[0]}", timeout=30).status_code, 404)
        for cid in admins_cvs[:1]:
            check(f"another account, the admin's CV {cid} (404)",
                  other.get(f"{url}/candidates/{cid}", timeout=30).status_code, 404)
            check(f"another account, reacting on the admin's CV (404)",
                  other.post(f"{url}/candidates/{cid}/feedback", json={"offer_id": 1, "action": "like"},
                             timeout=30).status_code, 404)

        # 3. The lab
        check("candidate account, the lab (403)", other.get(f"{url}/admin/config", timeout=30).status_code, 403)
        check("admin account, the lab (200)", admin.get(f"{url}/admin/config", timeout=30).status_code, 200)

        # 4. Sign out
        cookie = other.cookies.get("km_session")
        other.post(f"{url}/auth/logout", timeout=30)
        replay = requests.Session()
        replay.trust_env = False
        replay.cookies.set("km_session", cookie)
        check("old cookie after sign-out (401)", replay.get(f"{url}/auth/me", timeout=30).status_code, 401)
    finally:
        with psycopg.connect(settings.database_url) as conn:
            conn.execute("DELETE FROM users WHERE email = %s", (email,))

    print()
    for name, ok in checks:
        print(f"{'PASS' if ok else 'FAIL'}  {name}")
    print(f"\nTemporary account {email} deleted.")
    if not all(ok for _, ok in checks):
        sys.exit(1)


if __name__ == "__main__":
    main()
