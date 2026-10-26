"""Check the reaction, filter-value and admin routes against a running API.

The API must be running (uvicorn app.main:app, in another window). The
script signs in with an admin account, then:

1. reads the filter values (cities, contract types);
2. checks that the admin routes refuse a request that is not signed in;
3. checks that a test-set CV is invisible on the candidate routes (404);
4. with a CV uploaded by this account: dismisses its first recommendation
   and checks it leaves the deck, saves and unsaves the second, and checks
   that invalid reactions are rejected.

The reactions it logs are deleted at the end, so they do not count in the
online signals of the evaluation.

Usage (from the backend folder):
    python -m scripts.check_u0 --email you@example.com
"""
import argparse
import sys

import requests


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--email", required=True, help="an admin account")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    from app.config import settings
    from scripts.api_session import connect, sign_in
    url = args.url
    http = connect(url)
    anonymous = requests.Session()
    anonymous.trust_env = False
    sign_in(http, url, args.email, admin=True)
    checks: list[tuple[str, bool]] = []
    created: list[int] = []

    # 1. Filter values
    facets = http.get(f"{url}/offers/facets", timeout=30).json()
    print("Cities:   ", ", ".join(f"{f['value']} ({f['count']})" for f in facets["cities"][:6]))
    print("Contracts:", ", ".join(f"{f['value']} ({f['count']})" for f in facets["contract_types"]))
    checks.append(("facets: cities and contract types listed",
                   bool(facets["cities"]) and bool(facets["contract_types"])))

    # 2. Admin routes
    status = anonymous.get(f"{url}/admin/config", timeout=30).status_code
    checks.append((f"admin: not signed in refused (status {status})", status == 401))
    resp = http.get(f"{url}/admin/config", timeout=30)
    if resp.status_code != 200:
        raise SystemExit(f"/admin/config answered {resp.status_code}: restart uvicorn after git pull.")
    config = resp.json()
    print("Candidate configuration:", config["candidate_config"])
    print("Models with candidate embeddings:", ", ".join(config["embedded_models"]))
    checks.append(("admin: config readable when signed in as admin", "candidate_config" in config))

    # 3. Test-set privacy
    everyone = http.get(f"{url}/admin/candidates", timeout=30).json()
    test_cv = next(c for c in everyone if c["source"] == "test_set")
    status = http.get(f"{url}/candidates/{test_cv['id']}", timeout=30).status_code
    checks.append((f"candidate route: test-set CV hidden (status {status})", status == 404))
    status = http.get(f"{url}/candidates/{test_cv['id']}/recommendations", timeout=60).status_code
    checks.append((f"candidate route: no recommendations for a test-set CV (status {status})",
                   status == 404))

    # 4. Reactions, on an uploaded CV
    mine = http.get(f"{url}/candidates", timeout=30).json()
    upload = next((c for c in mine if c["status"] == "ready"), None)
    if upload is None:
        print("\nThis account has no CV ready: upload one in the app, then run this check again.")
    else:
        cid = upload["id"]
        base = f"{url}/candidates/{cid}"
        try:
            recs = http.get(f"{base}/recommendations", params={"k": 3}, timeout=120).json()
            items = recs["items"]
            print(f"\nCandidate {cid}: {recs['fusion']} fusion, {recs['model']}")
            for n, i in enumerate(items, 1):
                print(f"  {n}. {i['score']:.3f}  {i['title']}")
            checks.append(("recommendations ranked with the candidate configuration",
                           recs["fusion"] == config["candidate_config"]["fusion"]))
            first, second = items[0], items[1]

            def react(offer, action, position):
                r = http.post(f"{base}/feedback", json={"offer_id": offer["offer_id"], "action": action,
                                                        "position": position, "score": offer["score"]},
                              timeout=30)
                if r.status_code == 201:
                    created.append(r.json()["id"])
                return r.status_code

            status = react(first, "dismiss", 1)
            checks.append((f"dismiss logged (status {status})", status == 201))
            after = http.get(f"{base}/recommendations", params={"k": 3}, timeout=120).json()
            checks.append(("dismissed offer left the deck, which still has 3 cards",
                           first["offer_id"] not in [i["offer_id"] for i in after["items"]]
                           and len(after["items"]) == 3))

            react(second, "save", 2)
            saved = [s["offer_id"] for s in http.get(f"{base}/saved", timeout=30).json()]
            checks.append(("saved offer listed", second["offer_id"] in saved))
            react(second, "unsave", None)
            saved = [s["offer_id"] for s in http.get(f"{base}/saved", timeout=30).json()]
            checks.append(("unsaved offer no longer listed", second["offer_id"] not in saved))

            bad = http.post(f"{base}/feedback", json={"offer_id": first["offer_id"],
                                                      "action": "apply"}, timeout=30).status_code
            checks.append((f"unknown action rejected (status {bad})", bad == 422))
            bad = http.post(f"{base}/feedback", json={"offer_id": 10**9, "action": "like"},
                            timeout=30).status_code
            checks.append((f"unknown offer rejected (status {bad})", bad == 404))
        finally:
            delete_feedback(settings.database_url, created)

    print()
    for name, ok in checks:
        print(f"{'PASS' if ok else 'FAIL'}  {name}")
    if created:
        print(f"\n{len(created)} test reactions deleted.")


def delete_feedback(database_url: str, ids: list[int]) -> None:
    if not ids:
        return
    import psycopg
    with psycopg.connect(database_url) as conn:
        conn.execute("DELETE FROM feedback WHERE id = ANY(%s)", (ids,))


if __name__ == "__main__":
    main()
