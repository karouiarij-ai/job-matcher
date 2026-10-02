"""Step 1.2 probe: sitemap discovery + one offer page without JavaScript."""
import re
import time
import pathlib
import requests

HEADERS = {"User-Agent": "Mozilla/5.0 (academic PFE project, TekUP University)"}
OUT = pathlib.Path("data/raw")
OUT.mkdir(parents=True, exist_ok=True)


def get(url: str) -> str:
    r = requests.get(url, headers=HEADERS, timeout=30)
    r.encoding = "utf-8"  # force UTF-8 so accents are read correctly
    print(r.status_code, f"{len(r.text):>8} chars", url)
    time.sleep(2)  # polite rate limit
    return r.text


# 1. Sitemap: how many offer URLs does it list?
sitemap = get("https://www.tanitjobs.com/sitemap.xml")
(OUT / "sitemap.xml").write_text(sitemap, encoding="utf-8")
job_ids = set(re.findall(r"/job/(\d+)/", sitemap))
print(f"Offers listed in the sitemap: {len(job_ids)}  (home page announces 3381)")

# 2. One offer page: is the description in the raw HTML (no JavaScript needed)?
job = get("https://www.tanitjobs.com/job/2055368/")
(OUT / "sample_job.html").write_text(job, encoding="utf-8")
print("Description in raw HTML:", "Description de l" in job)
print("Expiration date in raw HTML:", "Date d'expiration" in job)