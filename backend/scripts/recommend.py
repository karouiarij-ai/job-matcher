"""Show the top offers recommended for a parsed CV.

Usage (from the backend folder):
    python -m scripts.recommend cv_79f103cf
    python -m scripts.recommend cv_79f103cf --models main baseline -k 10
    python -m scripts.recommend cv_79f103cf --methods early tfidf
    python -m scripts.recommend cv_79f103cf --methods early late --models main
    python -m scripts.recommend cv_79f103cf --methods late coverage --models main
    python -m scripts.recommend cv_79f103cf --methods late coverage --rules
    python -m scripts.recommend cv_79f103cf --city Tunis --city Ariana --min-score 0.5
    python -m scripts.recommend cv_79f103cf --no-language-filter

Methods: 'early' and 'late' (early and late fusion, once per embedding model
in --models) and 'tfidf' (lexical baseline, no embedding model). Late fusion
lines end with the per-field similarities: s = skills, d = description,
t = title (a dash when the field is missing on either side). 'coverage' is
late fusion with the skills field scored by skill coverage (ml/skills.py):
its 's' value is the coverage, and a second line lists the matched skills
count, the missing required skills and the skills found in the CV text. With two lists or more, the
pairwise overlaps are printed at the end: how many offers two lists share
in their top k. For tfidf, the CV's heaviest terms are printed too.

--rules adds the experience and education rules to late fusion and coverage
(RULE_WEIGHTS instead of the three-field weights): the per-field values gain
x = experience and e = education, and a line shows the candidate's years and
degree level against the offer's requirements.
"""
import argparse
import itertools
import sys
import time

from ml.embeddings import resolve_model
from ml.fields import candidate_field_texts
from ml.late_fusion import DEFAULT_WEIGHTS, RULE_WEIGHTS, recommend_late
from ml.recommend import Filters, candidate_languages, candidate_profile, recommend_early
from ml.tfidf import build_tfidf_index, recommend_tfidf


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("cv_key", help="anonymous CV id, e.g. cv_79f103cf")
    parser.add_argument("--methods", nargs="+", default=["early"], choices=["early", "late", "coverage", "tfidf"])
    parser.add_argument("--models", nargs="+", default=["main"],
                        help="embedding models for early and late fusion")
    parser.add_argument("-k", type=int, default=10)
    parser.add_argument("--city", action="append", default=[])
    parser.add_argument("--contract", action="append", default=[])
    parser.add_argument("--min-score", type=float)
    parser.add_argument("--no-language-filter", action="store_true")
    parser.add_argument("--rules", action="store_true",
                        help="add the experience and education rules to late fusion")
    args = parser.parse_args()
    weights = RULE_WEIGHTS if args.rules else DEFAULT_WEIGHTS
    letters = {"skills": "s", "description": "d", "title": "t",
               "experience": "x", "education": "e"}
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
                fields = ""
                if r.breakdown is not None:
                    fields = "  [" + " ".join(
                        f"{letters[f]} {r.breakdown[f].similarity:.2f}" if f in r.breakdown
                        else f"{letters[f]} -" for f in weights) + "]"
                print(f"  {rank:>2}. {r.score:.3f}  {r.title}  ({r.city or '-'}, "
                      f"{r.contract_type or '-'}, {r.language}){fields}")
                if r.skills is not None:
                    m = r.skills
                    n_req = len(m.matched) + len(m.missing)
                    n_nice = len(m.matched_nice) + len(m.missing_nice)
                    missing = ", ".join(h.skill for h in m.missing[:6]) + \
                        (" ..." if len(m.missing) > 6 else "")
                    in_text = ", ".join(h.skill for h in m.matched + m.matched_nice if h.via == "text")
                    print(f"        required {len(m.matched)}/{n_req}, nice {len(m.matched_nice)}/"
                          f"{n_nice}; missing: {missing or '-'}"
                          + (f"; found in CV text: {in_text}" if in_text else ""))
                if r.rules is not None:
                    print(f"        {r.rules.describe()}")

        if "early" in args.methods:
            for alias in args.models:
                model = resolve_model(alias)
                t0 = time.perf_counter()
                recs = recommend_early(conn, cid, model, args.k, filters)
                show(f"early {alias}: {model}", recs, (time.perf_counter() - t0) * 1000)

        if "late" in args.methods:
            for alias in args.models:
                model = resolve_model(alias)
                t0 = time.perf_counter()
                recs = recommend_late(conn, cid, model, args.k, filters, weights)
                show(f"late{' +rules' if args.rules else ''} {alias}: {model}", recs, (time.perf_counter() - t0) * 1000)

        if "coverage" in args.methods:
            for alias in args.models:
                model = resolve_model(alias)
                t0 = time.perf_counter()
                recs = recommend_late(conn, cid, model, args.k, filters, weights,
                                      skills="coverage")
                show(f"coverage{' +rules' if args.rules else ''} {alias}: {model}", recs, (time.perf_counter() - t0) * 1000)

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
