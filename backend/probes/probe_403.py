import requests

HEADERS = {"User-Agent": "Mozilla/5.0 (academic PFE project, TekUP University)"}
r = requests.get("https://www.tanitjobs.com/job/2055368/", headers=HEADERS, timeout=30)

print("Status:", r.status_code)
for h in ["Server", "cf-ray", "cf-mitigated", "Via", "X-Powered-By"]:
    print(f"{h}: {r.headers.get(h)}")
print("-" * 60)
print(r.text[:800])