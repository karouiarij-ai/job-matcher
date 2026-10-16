"""Annotation kit: what the labeling tool shows, and how labels come back.

The tool (labeling_tool.html) is one self-contained HTML file per annotator:
the pairs to judge, the anonymized profiles, the offers and the guide are
embedded as JSON, labels are saved in the browser as they are given, and an
export button writes them to a JSON file. Nothing to install and no server:
the second annotator opens the file in any browser, offline.

What is shown is chosen so that the judgment depends on the CV and the offer,
not on the systems being evaluated:

- Offer: the text a candidate would read on the job board (title, company,
  contract, the "Détails de l'annonce" requirements, full description). The
  skills extracted by the LLM are not shown: they feed the coverage method,
  and showing them would lead annotators to judge the extraction, which is
  circular.
- CV: the CV's own text, section by section, after the parser's redaction
  of name, email, phone, links and street address. Same principle as for
  offers: the parsed profile (title, experiences, degrees, skills, years)
  is what the systems use, so judging it would hide parsing errors from the
  evaluation (a job or a degree the parser missed is still in the CV the
  annotator reads). The contact, interests and header sections are left
  out, keeping from the header only short lines without digits or personal
  words (usually the job title). Location is not part of relevance: it is a
  hard filter the candidate sets. When the CV file is not available, the
  tool falls back to the parsed profile.
- Never shown: scores, ranks, the systems that retrieved the offer, city.
"""
from __future__ import annotations

import html
import json
import re
from datetime import datetime
from pathlib import Path

from evaluation.pooling import pair_id

LABELS = (0, 1, 2, 3)
LABELS_FORMAT = "jobmatcher-labels/1"
TEMPLATE = Path(__file__).with_name("labeling_tool.html")

PROFILE_FIELDS = ("title", "summary", "years_of_experience", "education", "languages",
                  "skills", "experiences", "experience_text")


def profile_for_display(profile: dict | None) -> dict:
    """The parts of a parsed profile the annotator sees (no location, no parser metadata)."""
    profile = profile or {}
    out = {name: profile.get(name) for name in PROFILE_FIELDS}
    out["experiences"] = [
        {"title": e.get("title"), "company": e.get("company")}
        for e in (profile.get("experiences") or []) if isinstance(e, dict)
    ]
    for name in ("education", "languages", "skills"):
        out[name] = list(out[name] or [])
    return out


SECTION_LABELS = {
    "summary": "Profil", "experience": "Expérience", "education": "Formation",
    "skills": "Compétences", "projects": "Projets", "certifications": "Certifications",
    "languages": "Langues",
}
HIDDEN_SECTIONS = {"contact", "interests"}
PERSONAL_WORDS = re.compile(
    r"\b(nee?|date de naissance|naissance|born|birth|age|nationalite|nationality|celibataire|"
    r"mariee?|married|single|etat civil|marital|permis|driving|adresse|address|sexe|gender)\b")


def _fold(text: str) -> str:
    import unicodedata
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def header_lines(header: str, max_lines: int = 3) -> str:
    """The few header lines worth showing: usually the job title.

    Lines with digits (age, birth date, postal code) or personal words
    (nationality, marital status, driving licence) are dropped.
    """
    keep = []
    for line in header.splitlines():
        line = line.strip(" \t·|•-–")
        if (line and len(line.split()) <= 10 and not re.search(r"\d", line)
                and not PERSONAL_WORDS.search(_fold(line))):
            keep.append(line)
    return "\n".join(keep[:max_lines])


def cv_sections_for_display(sections: dict[str, str]) -> list[dict]:
    """The sections of a redacted CV the annotator reads, in the CV's own order."""
    out = []
    for name, text in sections.items():
        if name in HIDDEN_SECTIONS or not text.strip():
            continue
        if name == "header":
            text = header_lines(text)
            if text:
                out.append({"name": "En-tête", "text": text})
            continue
        out.append({"name": SECTION_LABELS.get(name, name.capitalize()), "text": text.strip()})
    return out


def mask_name(sections: list[dict], name: str | None, mask: str = "[nom]") -> list[dict]:
    """Mask every word of the detected name in the shown sections.

    Second safety layer after the redaction, which removes the name where it
    stands as a line or a title part: here each of its words (3 letters or
    more) is masked wherever it appears, e.g. "Mme Doe" or "J. Doe".
    """
    words = [w for w in re.split(r"[\s'’-]+", name or "") if len(w) >= 3]
    if not words:
        return sections
    pattern = re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, words)) + r")(?!\w)", re.I)
    return [dict(s, text=pattern.sub(mask, s["text"])) for s in sections]


def offer_for_display(offer_id: int, title: str, company: str | None, contract_type: str | None,
                      description: str | None, raw: dict | None) -> dict:
    """The parts of an offer the annotator sees: what the job board shows, nothing computed."""
    raw = raw or {}
    return {
        "id": offer_id,
        "title": title,
        "company": company,
        "contract_type": contract_type,
        "experience": raw.get("experience"),
        "education_level": raw.get("education_level"),
        "languages": raw.get("languages"),
        "description": description or "",
    }


# ---------------------------------------------------------------- guide (Markdown subset)
_INLINE = [
    (re.compile(r"\*\*(.+?)\*\*"), r"<strong>\1</strong>"),
    (re.compile(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])"), r"<em>\1</em>"),
    (re.compile(r"`(.+?)`"), r"<code>\1</code>"),
]


def _inline(text: str) -> str:
    out = html.escape(text, quote=False)
    for pattern, repl in _INLINE:
        out = pattern.sub(repl, out)
    return out


def markdown_to_html(text: str) -> str:
    """Convert the subset of Markdown used by the annotation guide to HTML.

    Headings (#, ##, ###), paragraphs, bullet and numbered lists, pipe tables,
    horizontal rules, bold, italic and inline code. Enough for the guide, and
    no dependency: the same file is the guide in the repo and in the tool.
    """
    blocks: list[str] = []
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i].rstrip()
        if not line.strip():
            i += 1
            continue
        if m := re.match(r"^(#{1,3})\s+(.*)$", line):
            level = len(m.group(1))
            blocks.append(f"<h{level}>{_inline(m.group(2))}</h{level}>")
            i += 1
        elif re.match(r"^(-{3,}|\*{3,})$", line.strip()):
            blocks.append("<hr>")
            i += 1
        elif line.lstrip().startswith("|"):
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(re.match(r"^:?-{2,}:?$", c) for c in cells):
                    rows.append(cells)
                i += 1
            head, body = rows[0], rows[1:]
            blocks.append(
                "<table><thead><tr>" + "".join(f"<th>{_inline(c)}</th>" for c in head)
                + "</tr></thead><tbody>"
                + "".join("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in r) + "</tr>" for r in body)
                + "</tbody></table>")
        elif re.match(r"^\s*([-*]|\d+\.)\s+", line):
            ordered = bool(re.match(r"^\s*\d+\.", line))
            items = []
            while i < len(lines) and re.match(r"^\s*([-*]|\d+\.)\s+", lines[i]):
                items.append(re.sub(r"^\s*([-*]|\d+\.)\s+", "", lines[i].rstrip()))
                i += 1
                while i < len(lines) and lines[i].startswith("  ") and lines[i].strip() \
                        and not re.match(r"^\s*([-*]|\d+\.)\s+", lines[i]):
                    items[-1] += " " + lines[i].strip()
                    i += 1
            tag = "ol" if ordered else "ul"
            blocks.append(f"<{tag}>" + "".join(f"<li>{_inline(it)}</li>" for it in items) + f"</{tag}>")
        else:
            para = []
            while i < len(lines) and lines[i].strip() and not re.match(
                    r"^(#{1,3}\s|\s*([-*]|\d+\.)\s+|\s*\||-{3,}$)", lines[i]):
                para.append(lines[i].strip())
                i += 1
            blocks.append(f"<p>{_inline(' '.join(para))}</p>")
    return "\n".join(blocks)


# ---------------------------------------------------------------- kit
def build_kit(pool: dict, annotator: str, cv_keys: list[str], profiles: dict[str, dict],
              offers: dict[int, dict], warmup: str | None = None,
              cv_texts: dict[str, list[dict]] | None = None,
              only_pairs: set[str] | None = None, min_seconds_positive: float = 3.0,
              shown_labels: dict[str, dict[str, int]] | None = None) -> dict:
    """The data embedded in one annotator's tool.

    cv_keys: the CVs to judge, in order. warmup: an extra CV shown first,
    judged to practise the guide; its labels are kept but excluded from the
    agreement measure. cv_texts: the redacted CV sections to show
    (cv_sections_for_display); a CV without them is shown by its profile.
    only_pairs: keep only these pairs (a review kit); CVs left with none are
    dropped. min_seconds_positive: the tool refuses a 2 or 3 given before
    this many seconds on screen, the time needed to read the requirements.
    shown_labels: {pair id: {annotator: label}} displayed with each pair, for
    an adjudication kit only (never in a labeling kit: it must stay blind).
    """
    cv_texts = cv_texts or {}
    order = ([warmup] if warmup else []) + [c for c in cv_keys if c != warmup]
    cvs = []
    for cv_key in order:
        entry = pool["cvs"].get(cv_key)
        if entry is None:
            raise KeyError(f"{cv_key} is not in the pool")
        pairs = [{"id": pair_id(cv_key, p["offer_id"]), "offer_id": p["offer_id"]}
                 for p in entry["pairs"]]
        if only_pairs is not None:
            pairs = [p for p in pairs if p["id"] in only_pairs]
            if not pairs:
                continue
        cvs.append({
            "cv_key": cv_key,
            "warmup": cv_key == warmup,
            "profile": profiles[cv_key],
            "sections": cv_texts.get(cv_key),
            "pairs": pairs,
        })
    used = {p["offer_id"] for cv in cvs for p in cv["pairs"]}
    missing = used - set(offers)
    if missing:
        raise KeyError(f"offers missing from the display data: {sorted(missing)[:5]}")
    return {
        "kit_id": pool["kit_id"],
        "annotator": annotator,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "min_seconds_positive": min_seconds_positive,
        "shown_labels": shown_labels or {},
        "cvs": cvs,
        "offers": {str(oid): offers[oid] for oid in sorted(used)},
    }


def render_tool(kit: dict, guide_markdown: str, template: str | None = None) -> str:
    """The labeling tool as one HTML file, with the kit data and the guide embedded."""
    page = template if template is not None else TEMPLATE.read_text(encoding="utf-8")
    # "<" escaped so that no "</script>" in an offer can end the data block early
    data = json.dumps(kit, ensure_ascii=False).replace("<", "\\u003c")
    for marker in ("__KIT_JSON__", "__GUIDE_HTML__"):
        if page.count(marker) != 1:
            raise ValueError(f"template must contain {marker} exactly once")
    return (page.replace("__GUIDE_HTML__", markdown_to_html(guide_markdown))
                .replace("__KIT_JSON__", data))


# ---------------------------------------------------------------- labels
def select_review_pairs(labels: dict, positive_seconds: float = 4.0, one_seconds: float = 3.0,
                        min_cv_pairs: int = 10) -> dict[str, list[str]]:
    """Labels to judge again, blind, because they were given too fast to be reliable.

    A 2 or 3 depends on details (seniority, degree, internship, languages)
    that cannot be read in a few seconds, so fast positive labels are
    re-judged; fast 1s too, with a shorter limit. A fast 0 is kept: an
    unrelated title is enough to rule an offer out. Whole CVs labeled 0
    throughout are re-judged as well, to catch relevant offers missed at
    speed. Returns {reason: [pair ids]}; a pair is listed under one reason.
    """
    reasons: dict[str, list[str]] = {"fast_2_or_3": [], "fast_1": [], "all_zero_cv": []}
    by_cv: dict[str, list[str]] = {}
    for pid, e in labels.items():
        by_cv.setdefault(pid.split(":")[0], []).append(pid)
        secs = e.get("seconds") or 0
        if e["label"] >= 2 and secs < positive_seconds:
            reasons["fast_2_or_3"].append(pid)
        elif e["label"] == 1 and secs < one_seconds:
            reasons["fast_1"].append(pid)
    for cv, pids in sorted(by_cv.items()):
        if len(pids) >= min_cv_pairs and all(labels[p]["label"] == 0 for p in pids):
            reasons["all_zero_cv"].extend(pids)
    return {k: sorted(v) for k, v in reasons.items()}


def pending_review(reasons: dict[str, list[str]], reviewed) -> dict[str, list[str]]:
    """The review selection without the pairs already re-judged in an earlier review.

    The review runs after each pooling round; a pair reviewed once keeps its
    review label and is not proposed again (a second blind judgment would
    only add noise, and the tool would show it to the same reviewer twice).
    """
    done = set(reviewed)
    return {reason: [p for p in pairs if p not in done] for reason, pairs in reasons.items()}


def final_labels(*layers: dict) -> dict[str, int]:
    """The label of each pair, later layers overriding earlier ones.

    Order for the reference annotator: first pass, then blind review, then
    adjudication, e.g. final_labels(arij, arij_review, arij_adjudicated).
    """
    out: dict[str, int] = {}
    for layer in layers:
        for pid, e in (layer or {}).items():
            out[pid] = e["label"]
    return out


def disagreements(a: dict[str, int], b: dict[str, int], min_diff: int = 2) -> list[str]:
    """Pairs labeled by both annotators whose labels differ by at least min_diff points."""
    return sorted(p for p in a.keys() & b.keys() if abs(a[p] - b[p]) >= min_diff)


def valid_label(entry) -> bool:
    return (isinstance(entry, dict) and entry.get("label") in LABELS
            and isinstance(entry.get("at"), str))


def merge_labels(stored: dict, incoming: dict, known_pairs: set[str]) -> tuple[dict, dict]:
    """Merge an exported labels file into the labels kept for one annotator.

    For a pair labeled in both, the most recent judgment wins (ISO
    timestamps compare as text). Pairs not in the pool and malformed entries
    are skipped and counted. Returns (merged labels, counts).
    """
    merged = dict(stored)
    counts = {"added": 0, "updated": 0, "unchanged": 0, "unknown_pair": 0, "invalid": 0}
    for pid, entry in incoming.items():
        if pid not in known_pairs:
            counts["unknown_pair"] += 1
        elif not valid_label(entry):
            counts["invalid"] += 1
        elif pid not in merged:
            merged[pid] = entry
            counts["added"] += 1
        elif entry["at"] > merged[pid].get("at", ""):
            merged[pid] = entry
            counts["updated"] += 1
        else:
            counts["unchanged"] += 1
    return merged, counts


def read_export(path: Path) -> dict:
    """Read a labels file exported by the tool, checking its format."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("format") != LABELS_FORMAT:
        raise ValueError(f"{path.name} is not a labels export ({LABELS_FORMAT})")
    for key in ("kit_id", "annotator", "labels"):
        if key not in data:
            raise ValueError(f"{path.name} has no {key!r}")
    return data
