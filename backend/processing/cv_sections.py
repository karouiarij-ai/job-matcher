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
    "contact": ["contact", "contacts", "coordonnees", "informations personnelles",
                "personal information", "personal details", "infos"],
    "summary": ["profile", "profil", "summary", "professional summary", "about me",
                "a propos", "a propos de moi", "objective", "objectif", "profil professionnel"],
    "skills": ["skills", "technical skills", "key skills", "soft skills", "hard skills",
               "professional skills", "personal skills", "competences professionnelles",
               "competences", "competences techniques", "technologies", "outils",
               "expertise", "domaines d expertise", "domaines de competences", "aptitudes",
               "atouts", "qualites", "savoir faire"],
    "experience": ["experience", "experiences", "professional experience", "work experience",
                   "employment history", "experience professionnelle",
                   "experiences professionnelles", "experience professionnel",
                   "experiences professionnels", "parcours professionnel",
                   "stages", "stage", "internships", "internship"],
    "education": ["education", "education and training", "formation", "formations", "etudes",
                  "diplomes", "formation academique", "parcours academique"],
    "projects": ["projects", "personal projects", "academic projects", "projets",
                 "projets personnels", "projets academiques",
                 # academic work is not professional experience: kept out of the years count
                 "academic experience", "experience academique", "experiences academiques"],
    "languages": ["languages", "langues", "competences linguistiques", "language skills"],
    "certifications": ["certifications", "certificats", "certificates", "certificat",
                       "certificate"],
    "interests": ["interests", "hobbies", "centres d interet", "centre d interet",
                  "centres d interets", "center of interest", "centers of interest",
                  "centres of interest", "loisirs"],
}


def fold(text: str) -> str:
    """Lowercase, accent-free, alphanumeric words only. For matching, never for display."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


# "and", "et" and "&" are ignored when matching: "Education & Training" = "Education and training".
CONNECTORS = {"and", "et"}


def _heading_form(text: str) -> str:
    return " ".join(w for w in fold(text).split() if w not in CONNECTORS)


HEADINGS = {_heading_form(alias): key
            for key, aliases in SECTION_ALIASES.items() for alias in aliases}
# One-word aliases that are also ordinary words ("Technologies" can be an interest,
# "Contact" a skill). They may start a section, but never send the text back to a
# section that already appeared earlier in the CV.
WEAK_ALIASES = {"technologies", "outils", "expertise", "aptitudes", "atouts", "qualites",
                "stage", "stages", "internship", "internships", "contact", "contacts", "infos"}
# Same headings without spaces: letter-spaced headings ("E X P E R I E N C E") often lose
# the gap between words once the letters are joined back together.
HEADINGS_COMPACT = {alias.replace(" ", ""): key for alias, key in HEADINGS.items()}
# Words that may precede a heading: "L'expérience professionnelle", "Mes compétences".
LEADING_WORDS = {"l", "la", "le", "les", "mes", "my", "nos", "d", "des", "du"}
SPACED_LETTERS = re.compile(r"^(?:\S\s+){3,}\S$")
ADDRESS_WORDS = re.compile(r"\b(?:rue|avenue|av|street|road|boulevard|bd|cite|residence|"
                           r"immeuble|appartement|apt|route|impasse)\b")
NAME_TOKEN = re.compile(r"[^\W\d_]+(?:['’-][^\W\d_]+)*")
LINK_WORDS = re.compile(r"(?:linkedin|github|portfolio)(?: (?:linkedin|github|portfolio))*")


NAME_SEARCH_LINES = 15   # two-column templates often put the name after a contact sidebar


@dataclass
class ContactInfo:
    name: str | None = None
    emails: list[str] = field(default_factory=list)
    phones: list[str] = field(default_factory=list)
    links: list[str] = field(default_factory=list)
    addresses: list[str] = field(default_factory=list)


# Separators between the parts of a title line: "CV – Jane Doe – Comptable", "Jane Doe | Comptable"
TITLE_PARTS = re.compile(r"\s+[–—|·-]\s+|\s*[|·]\s*")
CV_WORDS = {"cv", "curriculum", "vitae", "resume"}
DOUBLE_SEPARATOR = re.compile(r"\s*[–—|·-](?:\s*[–—|·-])+\s*")   # left where a name was cut out


def name_in_title_line(line: str) -> str | None:
    """The name inside a title line such as "CV – Jane Doe – Comptable", or None.

    A part is taken for a name only when another part of the line is a CV
    marker or contains a job word, so a line like "Tunis | Ariana" is left alone.
    """
    parts = [p.strip() for p in TITLE_PARTS.split(line) if p.strip()]
    if len(parts) < 2:
        return None
    for i, part in enumerate(parts):
        others = parts[:i] + parts[i + 1:]
        if looks_like_name(part) and any(
                fold(o) in CV_WORDS or set(fold(o).split()) & (JOB_WORDS | CV_WORDS) for o in others):
            return part
    return None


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
    # The name is the first name-like line among the first non-empty lines. Headings
    # ("Centres D'intérêt") are skipped: they can look like a name.
    seen = 0
    for line in lines:
        candidate = collapse_spaced_letters(line).strip()
        if not candidate:
            continue
        seen += 1
        if seen > NAME_SEARCH_LINES:
            break
        if heading_key(candidate) is None and looks_like_name(candidate):
            info.name = candidate
            break
        if heading_key(candidate) is None and (inline := name_in_title_line(candidate)):
            info.name = inline
            break
    if info.name:
        # Remove every line that is the name, wherever it is (some CVs repeat it),
        # and the name where it appears inside a line ("CV – Jane Doe – Comptable").
        target = fold(info.name)
        inline = re.compile(r"\s+".join(map(re.escape, info.name.split())), re.I)
        lines = ["" if fold(collapse_spaced_letters(line)) == target
                 else _tidy_separators(DOUBLE_SEPARATOR.sub(" – ", inline.sub(" ", line)))
                 if inline.search(line) else line
                 for line in lines]

    cleaned: list[str] = []
    section = None
    for original in lines:
        key = heading_key(original)
        if key:
            section = key
        line = original
        # A street address is personal data: removed from the header and contact parts.
        if (section in (None, "contact") and ADDRESS_WORDS.search(fold(line))
                and re.search(r"\d", line) and len(line.split()) <= 12):
            info.addresses.append(line.strip())
            cleaned.append("")
            continue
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


def collapse_spaced_letters(line: str) -> str:
    """Join letter-spaced text: "E X P É R I E N C E" -> "EXPÉRIENCE".

    When the gap between words is wider than the gap between letters, the words
    stay apart; otherwise they are joined, and the compact heading table matches them.
    """
    stripped = line.strip()
    if not SPACED_LETTERS.match(stripped) or any(len(t) > 1 for t in stripped.split()):
        return line
    return " ".join(word.replace(" ", "") for word in re.split(r"\s{2,}", stripped))


def heading_key(line: str) -> str | None:
    stripped = collapse_spaced_letters(line).strip()
    if not stripped or stripped[0] in BULLETS or len(stripped.split()) > 5:
        return None
    words = _heading_form(stripped.rstrip(":")).split()
    while len(words) > 1 and words[0] in LEADING_WORDS:
        words = words[1:]
    folded = " ".join(words)
    return HEADINGS.get(folded) or HEADINGS_COMPACT.get(folded.replace(" ", ""))


def is_weak_heading(line: str) -> bool:
    return _heading_form(collapse_spaced_letters(line).strip().rstrip(":")) in WEAK_ALIASES


def split_sections(text: str) -> dict[str, str]:
    """Split a CV into sections. Text before the first heading is kept as "header".

    A heading is a short line that matches a known section title (English or French).
    Unknown headings (Volunteering, Publications...) stay inside the previous section.
    """
    sections: dict[str, list[str]] = {"header": []}
    current = "header"
    for line in text.split("\n"):
        key = heading_key(line)
        if key and is_weak_heading(line) and key in sections and key != current:
            key = None                      # e.g. "Technologies" listed among the interests
        if key:
            current = key
            sections.setdefault(current, [])
        else:
            sections[current].append(line)
    result = {name: _collapse_blank_lines(_drop_repeated_lines(lines))
              for name, lines in sections.items()}
    return {name: body for name, body in result.items() if body}


def _drop_repeated_lines(lines: list[str]) -> list[str]:
    """Drop exact repeats of lines of 3 words or more within a section.

    Some PDFs contain their content twice (two versions of the CV in one file);
    repeating it would double the prompt and the embedded text.
    """
    seen: set[str] = set()
    out = []
    for line in lines:
        key = " ".join(line.split())
        if len(key.split()) >= 3:
            if key in seen:
                continue
            seen.add(key)
        out.append(line)
    return out


def main() -> None:
    import argparse
    import sys

    from processing.cv_text import CVTextError, extract_cv_text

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
          f"addresses={len(info.addresses)} name_removed={info.name is not None}")
    for name, body in sections.items():
        print(f"{name:15s} {len(body):5d} chars")
    print("-" * 40)
    print(sections.get("header", "(no header)"))


if __name__ == "__main__":
    main()