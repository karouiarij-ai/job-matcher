"""A signed-in requests session for the check scripts.

The check scripts call a running API like the browser does: they sign in
through POST /auth/login and the session cookie is sent with every request.
The password is asked for at run time, never read from a file.
"""
import getpass

import requests


def connect(url: str) -> requests.Session:
    """A session to the API, after checking that it answers."""
    http = requests.Session()
    http.trust_env = False          # a corporate proxy must not intercept calls to localhost
    try:
        http.get(f"{url}/health", timeout=10).raise_for_status()
    except requests.RequestException as exc:
        raise SystemExit(f"API not reachable at {url} ({exc.__class__.__name__}).\n"
                         "Start it in another window, from backend: uvicorn app.main:app")
    return http


def sign_in(http: requests.Session, url: str, email: str, *, admin: bool = False) -> dict:
    """Sign the session in; return the user. Exits with a clear message on failure."""
    password = getpass.getpass(f"Password for {email}: ")
    resp = http.post(f"{url}/auth/login", json={"email": email, "password": password}, timeout=30)
    if resp.status_code != 200:
        raise SystemExit(f"Sign-in failed ({resp.status_code}): {resp.json().get('detail', resp.text)}")
    user = resp.json()
    if admin and user["role"] != "admin":
        raise SystemExit(f"{email} is not an admin account: "
                         f"python -m scripts.create_user {email} --promote")
    return user
