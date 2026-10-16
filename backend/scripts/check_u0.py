"""Check the reaction, filter-value and admin routes against a running API.

The API must be running (uvicorn app.main:app, in another window), with
ADMIN_TOKEN set in .env and db/init/09_feedback.sql applied. The script:

1. reads the filter values (cities, contract types);
2. checks that the admin routes refuse a request without the token;
3. checks that a test-set CV is invisible on the candidate routes (404);
4. with an uploaded CV: dismisses its first recommendation and checks it
   leaves the deck, saves and unsaves the second, and checks that invalid
   reactions are rejected.

The reactions it logs are deleted at the end, so they do not count in the
online signals of the evaluation.

Usage (from the backend folder):
    python -m scripts.check_u0
"""
import argparse
import sys

import requests


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    from app.config import settings
    if not settings.admin_token:
        raise SystemExit("Set ADMIN_TOKEN in .env, then restart the API.")
    http = requests.Session()
    http.trust_env = False          # a corporate proxy must not intercept calls to localhost
    admin = {"X-Admin-Token": settings.admin_token}
    url = args.url
    try:
        http.get(f"{url}/health", timeout=10).raise_for_status()
    except requests.RequestException as exc:
        raise SystemExit(f"API not reachable at {url} ({exc.__class__.__name__}).\n"
                         "Start it in another window, from backend: uvicorn app.main:app")
    checks: list[tuple[str, bool]] = []
    created: list[int] = []

    # 1. Filter values
    facets = http.get(f"{url}/offers/facets", timeout=30).json()
    print("Cities:   ", ", ".join(f"{f['value']} ({f['count']})" for f in facets["cities"][:6]))
    print("Contracts:", ", ".join(f"{f['value']} ({f['count']})" for f in facets["contract_types"]))
    checks.append(("facets: cities and contract types listed",
                   bool(facets["cities"]) and bool(facets["contract_types"])))

    # 2. Admin token
    status = http.get(f"{url}/admin/config", timeout=30).status_code
    checks.append((f"admin: no token refused (status {status})", status == 401))
    resp = http.get(f"{url}/admin/config", headers=admin, timeout=30)
    if resp.status_code != 200:
        detail = resp.json().get("detail", resp.text) if resp.content else ""
        hint = {503: "the running API has no ADMIN_TOKEN: restart uvicorn after editing .env",
                401: "the token in .env differs from the one the API loaded: restart uvicorn"}
        raise SystemExit(f"/admin/config answered {resp.status_code} ({detail}).\n"
                         f"Likely cause: {hint.get(resp.status_code, 'see the API window')}.")
    config = resp.json()
    print("Candidate configuration:", config["candidate_config"])
    print("Models with candidate embeddings:", ", ".join(config["embedded_models"]))
    checks.append(("admin: config readable with the token", "candidate_config" in config))

    # 3. Test-set privacy
    everyone = http.get(f"{url}/admin/candidates", headers=admin, timeout=30).json()
    test_cv = next(c for c in everyone if c["source"] == "test_set")
    status = http.get(f"{url}/candidates/{test_cv['id']}", timeout=30).status_code
    checks.append((f"candidate route: test-set CV hidden (status {status})", status == 404))
    status = http.get(f"{url}/candidates/{test_cv['id']}/recommendations", timeout=60).status_code
    checks.append((f"candidate route: no recommendations for a test-set CV (status {status})",
                   status == 404))

    # 4. Reactions, on an uploaded CV
    upload = next((c for c in everyone if c["source"] == "upload" and c["status"] == "ready"), None)
    if upload is None:
        print("\nNo uploaded CV is ready: upload one at /docs, then run this check again.")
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
