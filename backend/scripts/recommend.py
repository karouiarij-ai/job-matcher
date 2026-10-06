"""Show the top offers recommended for a parsed CV (early fusion).

Usage (from the backend folder):
    python -m scripts.recommend cv_79f103cf
    python -m scripts.recommend cv_79f103cf --models main baseline -k 10
    python -m scripts.recommend cv_79f103cf --city Tunis --city Ariana --min-score 0.5
    python -m scripts.recommend cv_79f103cf --no-language-filter

With two models, the lists are printed one after the other, followed by
their overlap: how many offers both models put in their top k.
"""
import argparse
import sys
import time

from ml.embeddings import resolve_model
from ml.recommend import Filters, candidate_languages, recommend_early


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("cv_key", help="anonymous CV id, e.g. cv_79f103cf")
    parser.add_argument("--models", nargs="+", default=["main"])
    parser.add_argument("-k", type=int, default=10)
    parser.add_argument("--city", action="append", default=[])
    parser.add_argument("--contract", action="append", default=[])
    parser.add_argument("--min-score", type=float)
    parser.add_argument("--no-language-filter", action="store_true")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    import psycopg

    from app.config import settings

    with psycopg.connect(settings.database_url) as conn:
        row = conn.execute("SELECT id, title, language, years_of_experience FROM candidates "
                           "WHERE cv_key = %s", (args.cv_key,)).fetchone()
        if row is None:
            raise SystemExit(f"Unknown CV {args.cv_key}: run scripts.load_candidates first.")
        cid, title, language, years = row
        spoken = candidate_languages(conn, cid)
        filters = Filters(languages=None if args.no_language_filter else spoken or None,
                          cities=args.city, contract_types=args.contract,
                          min_score=args.min_score)
        print(f"{args.cv_key}: title={title!r} cv_language={language} years={years} "
              f"readable={spoken} language_filter={filters.languages is not None}")

        tops = {}
        for alias in args.models:
            model = resolve_model(alias)
            t0 = time.perf_counter()
            recs = recommend_early(conn, cid, model, args.k, filters)
            ms = (time.perf_counter() - t0) * 1000
            tops[alias] = [r.offer_id for r in recs]
            print(f"\n[{alias}] {model}  ({len(recs)} offers, {ms:.0f} ms)")
            for rank, r in enumerate(recs, 1):
                print(f"  {rank:>2}. {r.score:.3f}  {r.title}  ({r.city or '-'}, "
                      f"{r.contract_type or '-'}, {r.language})")

        if len(tops) == 2:
            a, b = tops.values()
            print(f"\noverlap of the two top-{args.k} lists: {len(set(a) & set(b))}/{args.k}")


if __name__ == "__main__":
    main()
