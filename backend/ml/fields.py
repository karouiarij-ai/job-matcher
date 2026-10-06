"""Texts embedded for each field of a job offer and of a candidate profile.

Late fusion compares field by field (title, skills, description); early
fusion compares one 'full' text that concatenates the same fields. Building
both from the same pieces keeps the two methods comparable: they see exactly
the same content and differ only in where the fields are combined.

Offers and candidates use the same field names, so each field of a CV is
compared with its counterpart in an offer:

    CV field      built from                         offer field
    title         current or target job title        job title
    skills        extracted skills                   required + nice-to-have skills
    description   summary + experience section       job description
    full          title + skills + description       title + skills + description
"""

OFFER_FIELDS = ("full", "title", "skills", "description")


def _clean(text) -> str:
    return " ".join(str(text).split()) if text else ""


def _keep_lines(text) -> str:
    """Remove empty lines and trailing spaces, keep line breaks.

    Line breaks mark sentence boundaries for chunking, so they are kept.
    """
    return "\n".join(line.strip() for line in str(text or "").splitlines() if line.strip())


def _with_full(parts: dict[str, str]) -> dict[str, str]:
    """Drop empty fields, add 'full', return the fields in OFFER_FIELDS order."""
    fields = {name: text for name, text in parts.items() if text}
    if fields:
        fields["full"] = "\n".join(fields[name] for name in ("title", "skills", "description")
                                   if name in fields)
    return {name: fields[name] for name in OFFER_FIELDS if name in fields}


def skills_text(required, nice_to_have) -> str:
    """Join required then nice-to-have skills into one comma-separated text."""
    skills = [_clean(s) for s in (required or []) + (nice_to_have or [])]
    return ", ".join(s for s in skills if s)


def offer_field_texts(title, description, required_skills, nice_to_have_skills) -> dict[str, str]:
    """Return {field: text} for the non-empty fields of an offer, plus 'full'."""
    return _with_full({
        "title": _clean(title),
        "skills": skills_text(required_skills, nice_to_have_skills),
        "description": _keep_lines(description),
    })


def candidate_field_texts(profile: dict) -> dict[str, str]:
    """Return {field: text} for the non-empty fields of a parsed CV, plus 'full'.

    `profile` is a CandidateProfile as saved by cv_parse.py (a dict). Personal
    identifiers were removed before parsing, so none of these texts contains them.
    """
    description = "\n".join(_keep_lines(profile.get(key))
                            for key in ("summary", "experience_text") if profile.get(key))
    return _with_full({
        "title": _clean(profile.get("title")),
        "skills": skills_text(profile.get("skills"), None),
        "description": description,
    })