"""Run a SQL file or a single query against the project database."""
import argparse
from pathlib import Path

import psycopg

from app.config import settings


def main() -> None:
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--file", help="path to a .sql file")
    group.add_argument("--query", help="a single SQL statement")
    args = parser.parse_args()

    sql = Path(args.file).read_text(encoding="utf-8") if args.file else args.query
    with psycopg.connect(settings.database_url) as conn:
        cur = conn.execute(sql)
        if cur.description:
            for row in cur.fetchall():
                print(row)


if __name__ == "__main__":
    main()