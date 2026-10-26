"""Create an account, or give an existing one the admin role.

Admin accounts are never created through the API: whoever can run this
script already has access to the server and its database.

    python -m scripts.create_user you@example.com --admin     # asks for the password
    python -m scripts.create_user you@example.com --promote   # existing account becomes admin
"""
import argparse
import getpass
import sys

import psycopg

from app import accounts
from app.config import settings


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("email")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--admin", action="store_true", help="create the account with the admin role")
    group.add_argument("--promote", action="store_true", help="give an existing account the admin role")
    args = parser.parse_args()

    email = accounts.normalize_email(args.email)
    if problem := accounts.email_problem(email):
        sys.exit(problem)

    with psycopg.connect(settings.database_url) as conn:
        if args.promote:
            row = conn.execute("UPDATE users SET role = 'admin' WHERE lower(email) = %s RETURNING id",
                               (email,)).fetchone()
            if row is None:
                sys.exit(f"No account for {email}")
            print(f"{email} (id {row[0]}) is now an admin")
            return

        password = getpass.getpass("Password: ")
        if password != getpass.getpass("Repeat it: "):
            sys.exit("The passwords differ")
        if problem := accounts.password_problem(password, email):
            sys.exit(problem)
        try:
            row = conn.execute(
                "INSERT INTO users (email, password_hash, role) VALUES (%s, %s, %s) RETURNING id",
                (email, accounts.hash_password(password), "admin" if args.admin else "candidate"),
            ).fetchone()
        except psycopg.errors.UniqueViolation:
            sys.exit(f"An account already uses {email} (use --promote to make it admin)")
        print(f"Created {'admin' if args.admin else 'candidate'} account {email} (id {row[0]})")


if __name__ == "__main__":
    main()
