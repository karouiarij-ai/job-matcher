"""Step 1.2b: which Tunisian job boards accept polite automated requests?"""
import time
import pathlib
import requests

HEADERS = {"User-Agent": "Mozilla/5.0 (academic PFE project, TekUP University)"}
OUT = pathlib.Path("data/raw/robots")
OUT.mkdir(parents=True, exist_ok=True)

SITES = {
    "keejob": "https://www.keejob.com",
    "rekrute": "https://www.rekrute.com",
    "emploitunisie": "https://www.emploitunisie.com",
    "tuniemploi": "https://www.tuniemploi.com",
    "emploi_nat": "https://www.emploi.nat.tn",
}

for name, base in SITES.items():
    print(f"\n=== {name} ===")
    for path in ["/robots.txt", "/"]:
        try:
            r = requests.get(base + path, headers=HEADERS, timeout=30)
        except requests.RequestException as e:
            print(f"  {path:12} ERROR {type(e).__name__}")
            continue
        r.encoding = "utf-8"
        challenge = bool(r.headers.get("cf-mitigated")) or "Just a moment" in r.text[:3000]
        print(f"  {path:12} status={r.status_code} server={r.headers.get('Server')} challenge={challenge}")
        if path == "/robots.txt" and r.status_code == 200:
            (OUT / f"{name}.txt").write_text(r.text, encoding="utf-8")
            lines = [l.strip() for l in r.text.splitlines()]
            print(f"  full block ('Disallow: /'): {'Disallow: /' in lines}")
            for l in lines:
                if l.lower().startswith("sitemap"):
                    print(f"  {l}")
        time.sleep(2)  # polite rate limit