"""Show the top offers recommended for a parsed CV.

Usage (from the backend folder):
    python -m scripts.recommend cv_79f103cf
    python -m scripts.recommend cv_79f103cf --models main baseline -k 10
    python -m scripts.recommend cv_79f103cf --methods early tfidf
    python -m scripts.recommend cv_79f103cf --city Tunis --city Ariana --min-score 0.5
    python -m scripts.recommend cv_79f103cf --no-language-filter

Methods: 'early' (early fusion, once per embedding model in --models) and
'tfidf' (lexical baseline, no embedding model). With two lists or more, the
pairwise overlaps are printed at the end: how many offers two lists share
in their top k. For tfidf, the CV's heaviest terms are printed too.
"""
import argparse
import itertools
import sys
import time

from ml.embeddings import resolve_model
from ml.fields import candidate_field_texts
from ml.recommend import Filters, candidate_languages, candidate_profile, recommend_early
from ml.tfidf import build_tfidf_index, recommend_tfidf


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("cv_key", help="anonymous CV id, e.g. cv_79f103cf")
    parser.add_argument("--methods", nargs="+", default=["early"], choices=["early", "tfidf"])
    parser.add_argument("--models", nargs="+", default=["main"],
                        help="embedding models for early fusion")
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

        def show(label: str, recs, ms: float) -> None:
            tops[label] = [r.offer_id for r in recs]
            print(f"\n[{label}]  ({len(recs)} offers, {ms:.0f} ms)")
            for rank, r in enumerate(recs, 1):
                print(f"  {rank:>2}. {r.score:.3f}  {r.title}  ({r.city or '-'}, "
                      f"{r.contract_type or '-'}, {r.language})")

        if "early" in args.methods:
            for alias in args.models:
                model = resolve_model(alias)
                t0 = time.perf_counter()
                recs = recommend_early(conn, cid, model, args.k, filters)
                show(f"early {alias}: {model}", recs, (time.perf_counter() - t0) * 1000)

        if "tfidf" in args.methods:
            t0 = time.perf_counter()
            index = build_tfidf_index(conn)
            print(f"\nTF-IDF index: {len(index.offer_ids)} offers, "
                  f"{index.vocabulary_size} terms, built in {time.perf_counter() - t0:.1f} s")
            text = candidate_field_texts(candidate_profile(conn, cid) or {}).get("full", "")
            print("CV top terms: " + ", ".join(f"{t} ({w:.2f})" for t, w in index.top_terms(text)))
            t0 = time.perf_counter()
            recs = recommend_tfidf(conn, index, cid, args.k, filters)
            show("tfidf", recs, (time.perf_counter() - t0) * 1000)

        if len(tops) >= 2:
            print()
            for (a, la), (b, lb) in itertools.combinations(tops.items(), 2):
                print(f"overlap [{a}] vs [{b}]: {len(set(la) & set(lb))}/{args.k}")

if __name__ == "__main__":
    main()
