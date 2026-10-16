"""Check the recommendations endpoint against the ranking code, end to end.

The API must be running (uvicorn app.main:app, in another window), with
ADMIN_TOKEN set in .env: the check ranks a test-set CV through the admin
routes, the only ones that can choose the fusion method. For one CV, this
script:

1. asks the API for late-fusion recommendations and ranks the same CV
   in-process with recommend_late: same offers, same scores (parity);
2. checks that late-fusion offers carry their breakdown, base score, skills
   and requirements, and that the applied penalties match the scores;
3. checks that early-fusion offers are explained too, with every penalty 0;
4. checks that an unknown fusion method is rejected (422).

Both responses are saved as JSON in data/ref.

Usage (from the backend folder):
    python -m scripts.check_api
    python -m scripts.check_api cv_79f103cf -k 5
"""
import argparse
import json
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "data" / "ref"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("cv_key", nargs="?", default="cv_bc753249")
    parser.add_argument("-k", type=int, default=3)
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    from app.config import settings
    if not settings.admin_token:
        raise SystemExit("Set ADMIN_TOKEN in .env: this check uses the admin routes.")
    http = requests.Session()
    http.trust_env = False          # a corporate proxy must not intercept calls to localhost
    http.headers["X-Admin-Token"] = settings.admin_token
    try:
        http.get(f"{args.url}/health", timeout=10).raise_for_status()
    except requests.RequestException as exc:
        raise SystemExit(f"API not reachable at {args.url} ({exc.__class__.__name__}).\n"
                         "Start it in another window, from backend: uvicorn app.main:app")

    candidates = http.get(f"{args.url}/admin/candidates", timeout=30).json()
    cid = next((c["id"] for c in candidates if c["cv_key"] == args.cv_key), None)
    if cid is None:
        raise SystemExit(f"Unknown CV {args.cv_key}")
    base = f"{args.url}/admin/candidates/{cid}/recommendations"
    checks: list[tuple[str, bool]] = []

    # 1. Late fusion: API vs in-process ranking
    late = http.get(base, params={"fusion": "late", "k": args.k}, timeout=120).json()
    save(late, f"api_late_{args.cv_key}.json")
    expected = rank_in_process(cid, late["model"], args.k)
    print(f"{args.cv_key} (candidate {cid}), late fusion, top {args.k}:")
    for item, (oid, score) in zip(late["items"], expected):
        same = item["offer_id"] == oid and abs(item["score"] - score) < 1e-6
        print(f"  {'OK ' if same else 'DIFF'} {item['score']:.3f} (code {score:.3f})  {item['title']}")
    checks.append(("late: same offers and scores as the ranking code",
                   [(i["offer_id"], round(i["score"], 6)) for i in late["items"]]
                   == [(o, round(s, 6)) for o, s in expected]))

    # 2. Late fusion explanations
    items = late["items"]
    checks.append(("late: every offer has breakdown, base_score, skills, requirements",
                   bool(items) and all(i["breakdown"] and i["base_score"] is not None
                                       and i["skills"] and i["requirements"] for i in items)))
    checks.append(("late: score = base_score x (1 - penalties)",
                   all(abs(i["score"] - i["base_score"] * (1 - penalty_sum(i))) < 1e-6
                       for i in items)))
    for i in items:
        print(f"  {i['title']}: {describe(i)}")

    # 3. Early fusion explanations
    early = http.get(base, params={"fusion": "early", "k": args.k}, timeout=120).json()
    save(early, f"api_early_{args.cv_key}.json")
    checks.append(("early: offers explained (skills, requirements), no breakdown",
                   bool(early["items"]) and all(i["skills"] and i["requirements"]
                                                and i["breakdown"] is None
                                                for i in early["items"])))
    checks.append(("early: every penalty is 0", all(penalty_sum(i) == 0 for i in early["items"])))

    # 4. Validation
    status = http.get(base, params={"fusion": "hybrid"}, timeout=30).status_code
    checks.append((f"unknown fusion rejected (status {status})", status == 422))

    print()
    for name, ok in checks:
        print(f"{'PASS' if ok else 'FAIL'}  {name}")
    print(f"\nJSON saved in {OUT_DIR}")


def rank_in_process(cid: int, model: str, k: int) -> list[tuple[int, float]]:
    """The same request, ranked by the code instead of the API."""
    import psycopg

    from app.config import settings
    from ml.late_fusion import RULE_PENALTIES, recommend_late
    from ml.recommend import Filters, candidate_languages

    with psycopg.connect(settings.database_url) as conn:
        filters = Filters(languages=candidate_languages(conn, cid) or None)
        recs = recommend_late(conn, cid, model, k, filters, skills="coverage",
                              penalties=RULE_PENALTIES)
    return [(r.offer_id, r.score) for r in recs]


def penalty_sum(item: dict) -> float:
    req = item.get("requirements") or {}
    return sum((req.get(rule) or {}).get("penalty", 0.0) for rule in ("experience", "education"))


def describe(item: dict) -> str:
    """'skills 4/4 matched; exp 14.2 vs 2-5 (-3.7%); edu Bac vs Bac+3 (-7.5%)'."""
    s, req = item["skills"], item["requirements"]
    parts = [f"skills {len(s['matched'])}/{len(s['matched']) + len(s['missing'])} matched"]
    if req["experience"]:
        e = req["experience"]
        top = "+" if e["max_years"] is None else f"-{e['max_years']:g}"
        parts.append(f"exp {e['candidate_years']:g} vs {e['min_years']:g}{top} "
                     f"(-{100 * e['penalty']:.1f}%)")
    if req["education"]:
        e = req["education"]
        parts.append(f"edu {e['candidate_level']} vs {e['required_level']} "
                     f"(-{100 * e['penalty']:.1f}%)")
    return "; ".join(parts)


def save(data: dict, name: str) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / name).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
