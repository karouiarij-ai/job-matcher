"""Parse a CV into a structured candidate profile (local LLM + rules).

Pipeline: text extraction (cv_text) -> removal of name, email, phone and
links (cv_sections) -> section split -> one call to a local LLM through
Ollama -> validation with Pydantic -> rule-based fields.

Division of work between the LLM and the rules:
- the LLM reads unstructured text and returns short fields: job title,
  skills, job titles and companies of past roles, degrees, spoken
  languages, location. Its output is constrained by a JSON schema;
- rules compute what can be computed exactly: years of experience from the
  date ranges of the experience section (cv_dates, merged intervals) and
  ISO codes of spoken languages;
- long texts (experience section, summary) are copied verbatim from the CV,
  never rewritten by the LLM: generating them would be slow on a CPU and
  could alter their content. They are embedded as they are.

Usage:
    python backend/processing/cv_parse.py data/cvs/my_cv.pdf
    python backend/processing/cv_parse.py --batch data/cvs --out data/cvs/parsed
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import statistics
import time
import unicodedata
from datetime import date
from pathlib import Path
from typing import Callable

import requests
from pydantic import BaseModel, ValidationError

from processing.clean_offers import detect_language
from processing.cv_dates import experience_summary
from processing.cv_sections import heading_key

# Ollama runs on the host; in Docker Compose OLLAMA_URL points at host.docker.internal.
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434/api/chat")
DEFAULT_MODEL = "qwen2.5:3b"
MAX_CHARS = 7000          # about 2,000 tokens: fits num_ctx with room for the answer
MAX_SKILLS = 60
MAX_ITEM_CHARS = 60        # same limit as for offer skills: longer items are sentences
MIN_SKILLS = 8             # below this, a second LLM pass looks for skills in the experience

# Sections sent to the LLM, in this order. "interests" is left out: hobbies
# are not skills and would add noise to the skill list. "contact" is left out:
# it holds personal data (address), never needed for matching.
PROMPT_SECTIONS = ("header", "summary", "skills", "experience", "projects",
                   "education", "certifications", "languages")

OPTIONS = {"temperature": 0, "num_ctx": 4096, "num_predict": 800}
# Second attempt after an invalid answer: a repetition penalty breaks the loops
# a 3B model sometimes falls into on long lists (same fix as for the offers).
RETRY_OPTIONS = {"temperature": 0.2, "repeat_penalty": 1.15, "num_predict": 900, "seed": 42}

SYSTEM_PROMPT = """You read a CV (resume) written in French or English. It is split into sections and personal contact details were removed.
Return JSON with these keys:
- title: the candidate's current or target job title, as written in the CV (header or summary). Empty string if there is none.
- skills: skills the candidate has, found anywhere in the CV (skills section, experience, projects): tools, technologies, programming languages, methods, certifications, domain expertise. Each one short (1 to 4 words), copied as written. Do not include the category headings of the skills section (for example "Backend" or "Databases"), spoken languages, degrees, job titles, company names or personality traits.
- experiences: one item per job, internship or freelance mission, most recent first, with its job title and company name as written (empty company if not stated).
- education: one short item per degree or diploma with its field, as written.
- languages: spoken languages only, as written, without the level.
- location: the candidate's city or country if stated, else empty string.
Never invent information that is not in the CV."""


class LLMExperience(BaseModel):
    title: str
    company: str


class LLMOutput(BaseModel):
    """What the LLM must return. Every key is required by the JSON schema."""
    title: str
    skills: list[str]
    experiences: list[LLMExperience]
    education: list[str]
    languages: list[str]
    location: str


def _inline_refs(schema: dict) -> dict:
    """Replace "$ref" links by their definitions, so the schema is self-contained."""
    defs = schema.pop("$defs", {})

    def resolve(node):
        if isinstance(node, dict):
            if "$ref" in node:
                return resolve(defs[node["$ref"].split("/")[-1]])
            return {k: resolve(v) for k, v in node.items()}
        if isinstance(node, list):
            return [resolve(v) for v in node]
        return node

    return resolve(schema)


SCHEMA = _inline_refs(LLMOutput.model_json_schema())


class LLMSkills(BaseModel):
    skills: list[str]


SKILLS_SCHEMA = LLMSkills.model_json_schema()

SKILLS_PROMPT = """You read the experience and projects of a CV, in French or English.
Return JSON with one key, skills: the tools, technologies, programming languages, software, methods and professional skills the candidate used, as written in the text. Each one short (1 to 4 words). Do not include job titles, company names, degrees or spoken languages. Never invent a skill that is not in the text."""


class Experience(BaseModel):
    title: str
    company: str | None = None


class CandidateProfile(BaseModel):
    title: str | None
    language: str                       # language the CV is written in (fr, en, mixed...)
    skills: list[str]
    experiences: list[Experience]
    education: list[str]
    languages: list[str]
    language_codes: list[str]
    location: str | None
    years_of_experience: float | None   # None: no experience section found
    experience_text: str | None         # verbatim experience section
    summary: str | None                 # verbatim summary section
    parse_meta: dict


class CVParseError(Exception):
    pass


_LANGUAGE_CODES = {
    "francais": "fr", "french": "fr",
    "anglais": "en", "english": "en",
    "arabe": "ar", "arabic": "ar",
    "allemand": "de", "german": "de", "deutsch": "de",
    "italien": "it", "italian": "it", "italiano": "it",
    "espagnol": "es", "spanish": "es", "espanol": "es",
    "portugais": "pt", "portuguese": "pt",
    "turc": "tr", "turkish": "tr",
    "chinois": "zh", "chinese": "zh",
    "russe": "ru", "russian": "ru",
    "neerlandais": "nl", "dutch": "nl", "nederlands": "nl",
}


def _ascii_lower(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if not unicodedata.combining(c)).lower()


def language_codes(languages: list[str]) -> list[str]:
    """Map language names (French or English, any level suffix) to ISO 639-1 codes."""
    codes: list[str] = []
    for name in languages:
        for word in re.findall(r"[a-z]+", _ascii_lower(name)):
            code = _LANGUAGE_CODES.get(word)
            if code and code not in codes:
                codes.append(code)
    return codes


def clean_list(items, limit: int) -> list[str]:
    """Trim, drop empty or overlong items, remove case-insensitive duplicates."""
    seen: set[str] = set()
    out: list[str] = []
    for item in items or []:
        if not isinstance(item, str):
            continue
        value = " ".join(item.split()).strip(" -•.,;:")
        if value and len(value) <= MAX_ITEM_CHARS and value.casefold() not in seen:
            seen.add(value.casefold())
            out.append(value)
    return out[:limit]


_LABEL = re.compile(r"^[\s\-•*·▪►➢✓–]*([^:\n]{1,40}?)\s*:", re.MULTILINE)

# Category headings used inside skills sections. They name a group of skills,
# they are not skills themselves.
CATEGORY_WORDS = {
    "backend", "back end", "frontend", "front end", "databases", "database", "dbms",
    "bases de donnees", "tools", "outils", "programming", "programming languages",
    "langages", "langages de programmation", "frameworks", "libraries", "bibliotheques",
    "software", "logiciels", "applications and software", "engineering practices",
    "methodologies", "methodes", "others", "autres", "technologies", "languages",
}

LEVEL_WORDS = {
    "natif", "native", "maternelle", "langue", "courant", "fluent", "professional",
    "professionnel", "professionnelle", "bilingue", "bilingual", "intermediate",
    "intermediaire", "debutant", "beginner", "basic", "notions", "lu", "ecrit", "parle",
    "b", "c", "a", "level", "niveau", "bon", "good", "excellent", "mother", "tongue",
}


def _folded(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", _ascii_lower(text)))


def is_language_item(item: str) -> bool:
    """True for "Anglais", "French (fluent)", "Arabe : langue maternelle"..."""
    words = re.findall(r"[a-z]+", _ascii_lower(item))
    return (any(w in _LANGUAGE_CODES for w in words)
            and all(w in _LANGUAGE_CODES or w in LEVEL_WORDS for w in words))


def drop_category_labels(skills: list[str], sections: dict[str, str]) -> list[str]:
    """Remove headings taken for skills.

    Three kinds of headings are removed:
    - labels written before ":" in the skills section ("Backend: Java, Spring"),
      unless the same word is also listed as an item of that section;
    - section headings ("Technologies", "Compétences"), recognized by cv_sections;
    - common category words ("Databases", "Tools", "Programming languages").
    """
    section = sections.get("skills", "")
    labels = {_folded(m.group(1)) for m in _LABEL.finditer(section)}
    items = set()
    for line in section.splitlines():
        values = line.split(":", 1)[1] if ":" in line else ""
        items.update(_folded(v) for v in re.split(r"[,;|•·/]", values) if v.strip())

    kept = []
    for skill in skills:
        key = _folded(skill)
        if key in labels and key not in items:
            continue
        if heading_key(skill) is not None or key in CATEGORY_WORDS:
            continue
        kept.append(skill)
    return kept


def split_languages(skills: list[str], languages: list[str]) -> tuple[list[str], list[str]]:
    """Move spoken languages listed among the skills into the languages list."""
    kept, moved = [], list(languages)
    known = {_folded(l) for l in languages}
    for skill in skills:
        if is_language_item(skill):
            if _folded(skill) not in known:
                moved.append(skill)
                known.add(_folded(skill))
        else:
            kept.append(skill)
    return kept, moved


def build_messages(sections: dict[str, str]) -> tuple[list[dict], bool]:
    """Chat messages for the LLM, and whether the CV text was truncated."""
    parts = [f"## {name}\n{sections[name].strip()}"
             for name in PROMPT_SECTIONS if sections.get(name, "").strip()]
    text = "\n\n".join(parts)
    truncated = len(text) > MAX_CHARS
    messages = [{"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": f"CV:\n\n{text[:MAX_CHARS]}"}]
    return messages, truncated


def call_ollama(model: str, messages: list[dict], options: dict, schema: dict = SCHEMA) -> dict:
    payload = {
        "model": model,
        "messages": messages,
        "stream": False,
        "format": schema,
        "keep_alive": "30m",
        "options": options,
    }
    resp = requests.post(OLLAMA_URL, json=payload, timeout=900)
    resp.raise_for_status()
    return resp.json()


def _ask(model: str, messages: list[dict], call: Callable,
         output_type: type[BaseModel] = LLMOutput, schema: dict = SCHEMA):
    """Call the LLM, validate the answer, retry once. Returns (output, raw response, attempts)."""
    errors = []
    for attempt, options in enumerate((OPTIONS, {**OPTIONS, **RETRY_OPTIONS}), start=1):
        data = call(model, messages, options, schema)
        try:
            output = output_type.model_validate_json(data["message"]["content"])
            return output, data, attempt
        except (ValidationError, KeyError, TypeError) as exc:
            errors.append(f"attempt {attempt}: {type(exc).__name__}")
    raise CVParseError("invalid LLM answer after retry (" + "; ".join(errors) + ")")


def parse_sections(sections: dict[str, str], model: str = DEFAULT_MODEL,
                   today: date | None = None, call: Callable = call_ollama) -> CandidateProfile:
    """Build a candidate profile from an already redacted and split CV."""
    messages, truncated = build_messages(sections)
    if not messages[1]["content"].strip().removeprefix("CV:").strip():
        raise CVParseError("the CV has no text to parse")

    t0 = time.perf_counter()
    output, data, attempts = _ask(model, messages, call)

    experiences = [Experience(title=t, company=e.company.strip() or None)
                   for e in output.experiences if (t := " ".join(e.title.split()))]
    title = " ".join(output.title.split()) or (experiences[0].title if experiences else None)

    # Skills: headings, spoken languages and job titles are removed before the cap.
    job_titles = {_folded(t) for t in [title or ""] + [e.title for e in experiences]}

    def filter_skills(items: list[str], langs: list[str]) -> tuple[list[str], list[str]]:
        kept = drop_category_labels(clean_list(items, 10_000), sections)
        kept = [s for s in kept if _folded(s) not in job_titles]
        return split_languages(kept, langs)

    skills, languages = filter_skills(output.skills, clean_list(output.languages, 10))

    # Too few skills left (skills shown as logos, or headings only): second, focused pass
    # over the experience and projects text.
    second_pass = False
    source = "\n\n".join(sections[k].strip() for k in ("experience", "projects")
                          if sections.get(k, "").strip())
    if len(skills) < MIN_SKILLS and source:
        second_pass = True
        extra_messages = [{"role": "system", "content": SKILLS_PROMPT},
                          {"role": "user", "content": source[:MAX_CHARS]}]
        extra, extra_data, _ = _ask(model, extra_messages, call, LLMSkills, SKILLS_SCHEMA)
        found, languages = filter_skills(extra.skills, languages)
        known = {s.casefold() for s in skills}
        skills += [s for s in found if s.casefold() not in known]
    skills = skills[:MAX_SKILLS]
    seconds = time.perf_counter() - t0

    # Years: from the date ranges of the experience section. No date at all means
    # unknown (None), not zero.
    experience_text = sections.get("experience", "").strip() or None
    years = None
    if experience_text is not None:
        summary = experience_summary(experience_text, today)
        years = summary.years if summary.periods else None

    language, _shares = detect_language("\n".join(
        sections[k] for k in PROMPT_SECTIONS if sections.get(k)))

    return CandidateProfile(
        title=title,
        language=language,
        skills=skills,
        experiences=experiences,
        education=clean_list(output.education, 10),
        languages=languages,
        language_codes=language_codes(languages),
        location=" ".join(output.location.split()) or None,
        years_of_experience=years,
        experience_text=experience_text,
        summary=sections.get("summary", "").strip() or None,
        parse_meta={
            "model": model,
            "attempts": attempts,
            "skills_second_pass": second_pass,
            "truncated": truncated,
            "seconds": round(seconds, 1),
            "prompt_tokens": data.get("prompt_eval_count"),
            "output_tokens": data.get("eval_count"),
            "sections": list(sections),
        },
    )


def parse_cv_file(path: str | Path, model: str = DEFAULT_MODEL,
                  today: date | None = None, call: Callable = call_ollama,
                  on_stage: Callable[[str], None] | None = None) -> CandidateProfile:
    """Full pipeline for one PDF or DOCX file.

    on_stage, if given, is called with "reading" before the text extraction
    and "understanding" before the LLM: the API stores it so the interface
    can show which step a CV being parsed has reached.
    """
    from processing.cv_sections import redact_contact, split_sections
    from processing.cv_text import extract_cv_text

    if on_stage:
        on_stage("reading")
    cv = extract_cv_text(str(path))
    text, _contact = redact_contact(cv.text)   # identifiers are dropped here
    if on_stage:
        on_stage("understanding")
    profile = parse_sections(split_sections(text), model, today, call)
    profile.parse_meta["text_method"] = cv.method
    return profile


def cv_id(path: Path) -> str:
    """Anonymous, stable identifier for a CV file (its name contains the person's name)."""
    return "cv_" + hashlib.sha256(path.name.encode("utf-8")).hexdigest()[:8]


def run_batch(folder: Path, out_dir: Path, model: str) -> None:
    from processing.cv_text import CVTextError

    out_dir.mkdir(parents=True, exist_ok=True)
    index_path = out_dir / "index.json"   # local mapping id -> file name, never committed
    index = json.loads(index_path.read_text(encoding="utf-8")) if index_path.exists() else {}
    files = sorted(p for p in folder.iterdir() if p.suffix.lower() in {".pdf", ".docx"})

    ok = skipped = failed = 0
    timings = []
    for path in files:
        cid = cv_id(path)
        target = out_dir / f"{cid}.json"
        if target.exists():
            skipped += 1
            continue
        try:
            profile = parse_cv_file(path, model)
        except (CVParseError, CVTextError, requests.RequestException) as exc:
            failed += 1
            print(f"  FAILED {cid}: {exc}", flush=True)
            continue
        target.write_text(profile.model_dump_json(indent=2), encoding="utf-8")
        index[cid] = path.name
        index_path.write_text(json.dumps(index, indent=2, ensure_ascii=False), encoding="utf-8")
        ok += 1
        timings.append(profile.parse_meta["seconds"])
        print(f"  {cid}: lang={profile.language} skills={len(profile.skills)} "
              f"experiences={len(profile.experiences)} years={profile.years_of_experience} "
              f"attempts={profile.parse_meta['attempts']} "
              f"second_pass={profile.parse_meta['skills_second_pass']} "
              f"{profile.parse_meta['seconds']}s", flush=True)

    median = f"{statistics.median(timings):.1f}s" if timings else "-"
    print(f"files={len(files)} parsed={ok} skipped={skipped} failed={failed} median={median}")


def main() -> None:
    import argparse
    import sys

    parser = argparse.ArgumentParser(description="Parse CVs into candidate profiles")
    parser.add_argument("path", nargs="?", help="one CV file (PDF or DOCX)")
    parser.add_argument("--batch", help="folder of CVs to parse")
    parser.add_argument("--out", default="data/cvs/parsed", help="output folder for --batch")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    if args.batch:
        run_batch(Path(args.batch), Path(args.out), args.model)
    elif args.path:
        profile = parse_cv_file(args.path, args.model)
        # The long verbatim texts are summarized by their size to keep the output readable.
        shown = profile.model_dump(exclude={"experience_text", "summary"})
        print(json.dumps(shown, indent=2, ensure_ascii=False))
        print(f"experience_text={len(profile.experience_text or '')} chars, "
              f"summary={len(profile.summary or '')} chars")
    else:
        parser.error("give a CV file or --batch FOLDER")


if __name__ == "__main__":
    main()