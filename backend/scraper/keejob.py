"""Keejob scraper.

Finds offers through Keejob's job sitemap, downloads each NEW offer page once
(the raw HTML is kept on disk), parses it, and appends one JSON line per offer.

Usage, from the project root:
    python backend/scraper/keejob.py --limit 3     # fetch up to 3 new offers
    python backend/scraper/keejob.py --reparse     # rebuild the JSONL from saved HTML (no request)
"""
import argparse
import hashlib
import json
import re
import time
import xml.etree.ElementTree as ET
from datetime import date, datetime, timezone
from pathlib import Path
from urllib import robotparser

import requests
from bs4 import BeautifulSoup

BASE = "https://www.keejob.com"
SITEMAP = f"{BASE}/sitemap-jobs.xml"
USER_AGENT = "Mozilla/5.0 (compatible; JobMatcherPFE/0.1; academic project, TekUP University)"
DELAY_S = 2.0  # seconds between two requests (polite rate limit)

ROOT = Path(__file__).resolve().parents[2]          # job-matcher/
RAW_DIR = ROOT / "data" / "raw" / "keejob"          # one .html file per offer
OUT_FILE = ROOT / "data" / "offers" / "keejob.jsonl"

FR_MONTHS = {
    "janvier": 1, "février": 2, "fevrier": 2, "mars": 3, "avril": 4, "mai": 5,
    "juin": 6, "juillet": 7, "août": 8, "aout": 8, "septembre": 9,
    "octobre": 10, "novembre": 11, "décembre": 12, "decembre": 12,
}

# Labels of the "Détails de l'annonce" block -> our field names
DETAIL_LABELS = {
    "Référence": "reference",
    "Date de publication": "published_raw",
    "Lieu de travail": "location",
    "Mode de travail": "work_mode",
    "Expérience requise": "experience",
    "Niveau d'études": "education_level",
    "Salaire proposé": "salary",
    "Disponibilité": "contract_type",
    "Langues": "languages",
}


# ---------------------------------------------------------------- HTTP
class PoliteClient:
    """HTTP client that checks robots.txt before every request and waits between requests."""

    def __init__(self) -> None:
        self.session = requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        self._last = 0.0
        self.robots = robotparser.RobotFileParser()
        self.robots.parse(self._raw_get(f"{BASE}/robots.txt").splitlines())

    def _raw_get(self, url: str) -> str:
        wait = DELAY_S - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        r = self.session.get(url, timeout=30)
        self._last = time.monotonic()
        r.raise_for_status()
        r.encoding = "utf-8"
        return r.text

    def get(self, url: str) -> str:
        if not self.robots.can_fetch(USER_AGENT, url):
            raise PermissionError(f"robots.txt disallows {url}")
        return self._raw_get(url)


# ---------------------------------------------------------------- sitemap
def read_sitemap(client: PoliteClient) -> list[dict]:
    """Return [{id, url, lastmod}] for every offer listed in the job sitemap."""
    xml = client.get(SITEMAP)
    ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    root = ET.fromstring(xml.encode("utf-8"))
    entries = []
    for node in root.findall("sm:url", ns):
        loc = node.findtext("sm:loc", namespaces=ns) or ""
        match = re.search(r"/offres-emploi/(\d+)/", loc)
        if match:
            entries.append({
                "id": match.group(1),
                "url": loc,
                "lastmod": node.findtext("sm:lastmod", namespaces=ns),
            })
    return entries


# ---------------------------------------------------------------- parsing
def clean(text: str | None) -> str | None:
    if not text:
        return None
    text = re.sub(r"\s+", " ", text).strip()
    return text or None


def parse_fr_date(text: str | None) -> str | None:
    """'2 octobre 2026' -> '2026-10-02'."""
    m = re.search(r"(\d{1,2})\s+([a-zéû]+)\s+(\d{4})", (text or "").lower())
    if m and m.group(2) in FR_MONTHS:
        return date(int(m.group(3)), FR_MONTHS[m.group(2)], int(m.group(1))).isoformat()
    return None


def find_label(soup: BeautifulSoup, label: str):
    """Find the tag whose own text is exactly `label` (headings first, then other tags)."""
    for names in ({"h2", "h3", "h4", "h5", "h6", "dt"}, {"strong", "span", "p", "div", "label"}):
        tag = soup.find(lambda t: t.name in names and t.get_text(strip=True) == label)
        if tag is not None:
            return tag
    return None


def value_after(label_tag) -> str | None:
    """Text of the element that follows a label (or the label's parent text minus the label)."""
    sibling = label_tag.find_next_sibling()
    if sibling is not None:
        return clean(sibling.get_text(" ", strip=True))
    parent_text = label_tag.parent.get_text(" ", strip=True) if label_tag.parent else ""
    return clean(parent_text.replace(label_tag.get_text(strip=True), "", 1))


def section_text(soup: BeautifulSoup, heading: str) -> str | None:
    """All text under a section heading, line breaks kept, until the 'Partager' block."""
    head = find_label(soup, heading)
    if head is None:
        return None
    parts = []
    for sib in head.find_next_siblings():
        txt = sib.get_text("\n", strip=True)
        if sib.name in {"h1", "h2"} or txt.startswith("Partager"):
            break
        parts.append(txt)
    if not parts and head.parent is not None:
        parts = [head.parent.get_text("\n", strip=True).replace(heading, "", 1)]
    text = "\n".join(p for p in parts if p).split("Partager")[0]
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text or None


ANONYMOUS_COMPANIES = {"entreprise anonyme", "anonyme", "confidentiel"}


BLOCK_TAGS = ["p", "div", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section"]


def html_to_text(fragment: str | None) -> str | None:
    """HTML fragment -> plain text. Line breaks only at block boundaries, so bold
    words (<b>, <strong>) stay inside their sentence; list items start with '- '."""
    if not fragment:
        return None
    soup = BeautifulSoup(fragment, "lxml")
    for br in soup.find_all("br"):
        br.replace_with("\n")
    for li in soup.find_all("li"):
        li.insert(0, "- ")
    for block in soup.find_all(BLOCK_TAGS):
        block.append("\n")
    text = soup.get_text().replace("\xa0", " ")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line and line != "-") or None


def read_jobposting(soup: BeautifulSoup) -> dict:
    """Return the schema.org JobPosting object embedded as JSON-LD, or {} if absent."""
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
        except json.JSONDecodeError:
            continue
        candidates = data if isinstance(data, list) else data.get("@graph", [data])
        for item in candidates:
            if isinstance(item, dict) and item.get("@type") == "JobPosting":
                return item
    return {}


def parse_offer(html: str, entry: dict) -> dict:
    soup = BeautifulSoup(html, "lxml")
    jp = read_jobposting(soup)                      # structured data (preferred)
    address = (jp.get("jobLocation") or {}).get("address") or {}

    # --- title, company, description: JSON-LD first, HTML as fallback
    h1 = soup.find("h1")
    title = clean(jp.get("title")) or (clean(h1.get_text(" ", strip=True)) if h1 else None)

    company = clean((jp.get("hiringOrganization") or {}).get("name"))
    if company is None:
        link = soup.select_one('a[href*="/offres-emploi/entreprises/"]')
        company = clean(link.get_text(" ", strip=True)) if link else None
    anonymous = company is None or company.lower() in ANONYMOUS_COMPANIES

    description = html_to_text(jp.get("description"))
    if description is None:
        prose = soup.select_one("div.prose")
        description = html_to_text(str(prose)) if prose else None

    sector = re.search(r"Secteur\s*:\s*([^\n]+)", soup.get_text("\n"))

    offer = {
        "source": "keejob",
        "source_id": entry["id"],
        "offer_key": hashlib.sha256(f"keejob:{entry['id']}".encode()).hexdigest(),
        "source_url": entry.get("url") or jp.get("url"),
        "lastmod": entry.get("lastmod"),
        "title": title,
        "company": None if anonymous else company,
        "company_anonymous": anonymous,
        "sector": clean(sector.group(1)) if sector else None,
        "city": clean(address.get("addressLocality")),
        "region": clean(address.get("addressRegion")),
        "country": clean(address.get("addressCountry")),
        "employment_type": jp.get("employmentType"),   # normalized: FULL_TIME, PART_TIME...
        "valid_through": (jp.get("validThrough") or "")[:10] or None,
    }

    # --- fields only shown in the HTML "Détails de l'annonce" block
    for label, field in DETAIL_LABELS.items():
        tag = find_label(soup, label)
        offer[field] = value_after(tag) if tag is not None else None

    offer["published_at"] = (jp.get("datePosted") or "")[:10] or parse_fr_date(offer["published_raw"])
    offer["description"] = description
    offer["scraped_at"] = entry.get("scraped_at") or datetime.now(timezone.utc).isoformat(timespec="seconds")
    # Sanity check: the reference printed on the page must equal the id in the URL
    offer["parse_ok"] = offer["reference"] == entry["id"] and bool(title) and bool(description)
    return offer


def reparse_all() -> None:
    """Rebuild the JSONL from the saved HTML files, without any request to the site."""
    previous = {}
    if OUT_FILE.exists():
        with OUT_FILE.open(encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    rec = json.loads(line)
                    previous[rec["source_id"]] = rec
    files = sorted(RAW_DIR.glob("*.html"))
    tmp = OUT_FILE.with_suffix(".tmp")
    ok = 0
    with tmp.open("w", encoding="utf-8") as out:
        for path in files:
            old = previous.get(path.stem, {})
            entry = {"id": path.stem, "url": old.get("source_url"),
                     "lastmod": old.get("lastmod"), "scraped_at": old.get("scraped_at")}
            offer = parse_offer(path.read_text(encoding="utf-8"), entry)
            out.write(json.dumps(offer, ensure_ascii=False) + "\n")
            ok += offer["parse_ok"]
    tmp.replace(OUT_FILE)
    print(f"Reparsed {len(files)} saved pages: parse_ok for {ok}/{len(files)} -> {OUT_FILE}")


# ---------------------------------------------------------------- main
def load_saved_ids() -> set[str]:
    if not OUT_FILE.exists():
        return set()
    with OUT_FILE.open(encoding="utf-8") as f:
        return {json.loads(line)["source_id"] for line in f if line.strip()}


def scrape(limit: int | None = None, log=print) -> dict:
    """Fetch the offers listed in the sitemap that are not saved yet (at most `limit`).

    Returns the counts of the run and the ids listed in the sitemap, which the
    refresh uses to expire the offers that are no longer listed.
    """
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    OUT_FILE.parent.mkdir(parents=True, exist_ok=True)

    client = PoliteClient()
    entries = read_sitemap(client)
    saved = load_saved_ids()
    new = [e for e in entries if e["id"] not in saved]
    todo = new[:limit] if limit is not None else new
    log(f"Sitemap: {len(entries)} offers | already saved: {len(saved)} | "
        f"new: {len(new)} | to fetch now: {len(todo)}")

    ok = errors = parse_failed = 0
    with OUT_FILE.open("a", encoding="utf-8") as out:
        for i, entry in enumerate(todo, 1):
            try:
                html = client.get(entry["url"])
                (RAW_DIR / f"{entry['id']}.html").write_text(html, encoding="utf-8")
                offer = parse_offer(html, entry)
                out.write(json.dumps(offer, ensure_ascii=False) + "\n")
                out.flush()
                ok += 1
                parse_failed += not offer["parse_ok"]
                log(f"[{i}/{len(todo)}] {entry['id']} parse_ok={offer['parse_ok']} | "
                    f"{offer['title']} | {offer['company']} | {offer['location']} | {offer['published_at']}")
            except Exception as exc:  # one bad page must not stop the whole run
                errors += 1
                log(f"[{i}/{len(todo)}] {entry['id']} ERROR {type(exc).__name__}: {exc}")

    log(f"Done: {ok} saved, {errors} errors -> {OUT_FILE}")
    return {"sitemap_ids": {e["id"] for e in entries}, "sitemap_size": len(entries),
            "already_saved": len(saved), "new_listed": len(new), "fetched": ok,
            "fetch_errors": errors, "parse_failed": parse_failed,
            "left_for_next_run": len(new) - len(todo)}


def main() -> None:
    parser = argparse.ArgumentParser(description="Scrape Keejob job offers.")
    parser.add_argument("--limit", type=int, default=3, help="max number of NEW offers to fetch")
    parser.add_argument("--reparse", action="store_true", help="rebuild the JSONL from saved HTML only")
    args = parser.parse_args()
    if args.reparse:
        reparse_all()
        return
    scrape(args.limit)


if __name__ == "__main__":
    main()