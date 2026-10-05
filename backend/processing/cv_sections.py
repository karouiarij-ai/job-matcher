"""Remove personal identifiers from CV text and split it into sections.

Rule-based, no LLM, no network. Two goals:
  - privacy: name, email, phone number and links are taken out of the text that is
    parsed and embedded. They are returned separately (for the profile review
    screen) and never go into an embedding or a prompt;
  - cost: the LLM only needs the skills, experience and education sections, so
    splitting the text first keeps its prompt short (a CPU is slow at long prompts).

Usage:
    python backend/processing/cv_sections.py path/to/cv.pdf
(prints the size of each section and the redacted header, never the full text)
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
URL = re.compile(r"(?:https?://|www\.)\S+|\b(?:linkedin|github)\.com/\S*", re.I)
PHONE = re.compile(r"(?<![\w/])\+?\d[\d ().-]{6,}\d(?![\w/])")

BULLETS = "•-–—*·▪●"
SEPARATORS = "·|•,;:–—- \t"

# A first line made of these words is a job title, not a person's name.
JOB_WORDS = {
    "engineer", "developer", "manager", "analyst", "consultant", "designer", "intern",
    "ingenieur", "developpeur", "technicien", "technicienne", "responsable", "assistant",
    "assistante", "comptable", "chef", "directeur", "directrice", "stagiaire", "commercial",
    "commerciale", "vendeur", "vendeuse", "chauffeur", "curriculum", "vitae", "cv", "resume",
}

SECTION_ALIASES = {
    "summary": ["profile", "profil", "summary", "professional summary", "about me",
                "a propos", "a propos de moi", "objective", "objectif", "profil professionnel"],
    "skills": ["skills", "technical skills", "key skills", "competences",
               "competences techniques", "technologies", "outils"],
    "experience": ["experience", "experiences", "professional experience", "work experience",
                   "employment history", "experience professionnelle",
                   "experiences professionnelles", "parcours professionnel"],
    "education": ["education", "education and training", "formation", "formations", "etudes",
                  "diplomes", "formation academique", "parcours academique"],
    "projects": ["projects", "personal projects", "projets", "projets personnels"],
    "languages": ["languages", "langues", "competences linguistiques"],
    "certifications": ["certifications", "certificats"],
    "interests": ["interests", "hobbies", "centres d interet", "loisirs"],
}


def fold(text: str) -> str:
    """Lowercase, accent-free, alphanumeric words only. For matching, never for display."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


HEADINGS = {fold(alias): key for key, aliases in SECTION_ALIASES.items() for alias in aliases}
NAME_TOKEN = re.compile(r"[^\W\d_]+(?:['’-][^\W\d_]+)*")
LINK_WORDS = re.compile(r"(?:linkedin|github|portfolio)(?: (?:linkedin|github|portfolio))*")


@dataclass
class ContactInfo:
    name: str | None = None
    emails: list[str] = field(default_factory=list)
    phones: list[str] = field(default_factory=list)
    links: list[str] = field(default_factory=list)


def looks_like_name(line: str) -> bool:
    tokens = line.split()
    if not 2 <= len(tokens) <= 4:
        return False
    for token in tokens:
        if not NAME_TOKEN.fullmatch(token) or not token[0].isupper():
            return False
    return not any(fold(token) in JOB_WORDS for token in tokens)


def _mask_phone(match: re.Match, found: list[str]) -> str:
    text = match.group(0)
    numbers = re.findall(r"\d+", text)
    digits = sum(len(n) for n in numbers)
    if digits < 8 or digits > 15:
        return text
    if all(len(n) == 4 and n[:2] in ("19", "20") for n in numbers):   # years, not a phone
        return text
    found.append(text.strip())
    return " "


def _tidy_separators(line: str) -> str:
    line = re.sub(r"(?:\s*[·|•]\s*){2,}", " · ", line)
    return line.strip(SEPARATORS)


def _collapse_blank_lines(lines: list[str]) -> str:
    out: list[str] = []
    for line in lines:
        line = line.strip()
        if line or (out and out[-1]):
            out.append(line)
    return "\n".join(out).strip()


def redact_contact(text: str) -> tuple[str, ContactInfo]:
    """Return the text without name, email, phone and links, and what was removed."""
    info = ContactInfo()
    lines = text.split("\n")
    for i, line in enumerate(lines):          # the name is the first non-empty line
        if line.strip():
            if looks_like_name(line.strip()):
                info.name = line.strip()
                lines[i] = ""
            break
    cleaned: list[str] = []
    for original in lines:
        line = original
        info.emails += EMAIL.findall(line)
        line = EMAIL.sub(" ", line)
        info.links += URL.findall(line)
        line = URL.sub(" ", line)
        line = PHONE.sub(lambda m: _mask_phone(m, info.phones), line)
        if line != original:
            line = _tidy_separators(line)
        if LINK_WORDS.fullmatch(fold(line)):  # a bare "LinkedIn · GitHub" line
            line = ""
        cleaned.append(line)
    return _collapse_blank_lines(cleaned), info


def heading_key(line: str) -> str | None:
    stripped = line.strip()
    if not stripped or stripped[0] in BULLETS or len(stripped.split()) > 5:
        return None
    return HEADINGS.get(fold(stripped.rstrip(":")))


def split_sections(text: str) -> dict[str, str]:
    """Split a CV into sections. Text before the first heading is kept as "header".

    A heading is a short line that matches a known section title (English or French).
    Unknown headings (Volunteering, Publications...) stay inside the previous section.
    """
    sections: dict[str, list[str]] = {"header": []}
    current = "header"
    for line in text.split("\n"):
        key = heading_key(line)
        if key:
            current = key
            sections.setdefault(current, [])
        else:
            sections[current].append(line)
    result = {name: _collapse_blank_lines(lines) for name, lines in sections.items()}
    return {name: body for name, body in result.items() if body}


def main() -> None:
    import argparse
    import sys

    from cv_text import CVTextError, extract_cv_text

    parser = argparse.ArgumentParser(description="Show how a CV is split into sections")
    parser.add_argument("path")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    try:
        cv = extract_cv_text(args.path)
    except CVTextError as exc:
        raise SystemExit(f"error: {exc}")
    text, info = redact_contact(cv.text)
    sections = split_sections(text)
    print(f"method={cv.method} emails={len(info.emails)} phones={len(info.phones)} "
          f"name_removed={info.name is not None}")
    for name, body in sections.items():
        print(f"{name:15s} {len(body):5d} chars")
    print("-" * 40)
    print(sections.get("header", "(no header)"))


if __name__ == "__main__":
    main()