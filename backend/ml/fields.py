"""Texts embedded for each field of a job offer.

Late fusion compares field by field (title, skills, description); early
fusion compares one 'full' text that concatenates the same fields. Building
both from the same pieces keeps the two methods comparable: they see exactly
the same content and differ only in where the fields are combined.
"""

OFFER_FIELDS = ("full", "title", "skills", "description")


def _clean(text) -> str:
    return " ".join(str(text).split()) if text else ""


def skills_text(required, nice_to_have) -> str:
    """Join required then nice-to-have skills into one comma-separated text."""
    skills = [_clean(s) for s in (required or []) + (nice_to_have or [])]
    return ", ".join(s for s in skills if s)


def offer_field_texts(title, description, required_skills, nice_to_have_skills) -> dict[str, str]:
    """Return {field: text} for the non-empty fields of an offer, plus 'full'."""
    parts = {
        "title": _clean(title),
        "skills": skills_text(required_skills, nice_to_have_skills),
        # The description keeps its line breaks: they mark sentence boundaries
        # for chunking. Only empty lines and trailing spaces are removed.
        "description": "\n".join(
            line.strip() for line in str(description or "").splitlines() if line.strip()
        ),
    }
    fields = {name: text for name, text in parts.items() if text}
    if fields:
        fields["full"] = "\n".join(fields[name] for name in ("title", "skills", "description")
                                   if name in fields)
    return {name: fields[name] for name in OFFER_FIELDS if name in fields}
