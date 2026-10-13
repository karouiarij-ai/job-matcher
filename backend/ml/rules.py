"""Rule components of late fusion: experience and education requirements.

Embeddings compare meaning, not quantities: "3 years" and "Entre 2 et 5 ans"
are close in meaning, but no cosine similarity says that 3 falls inside the
range. These two components compare the requirement of an offer with the
candidate's profile by explicit rules, and each returns a score in [0, 1]
that late fusion combines with the similarity fields.

Offer side: Keejob's "Détails de l'annonce" block (offers.raw) gives a
categorical requirement for both: 6 experience categories ("Entre 2 et 5
ans") and 10 education levels ("Bac + 3", "Formations professionnelles").
Candidate side: years of experience computed from the CV's date ranges
(processing/cv_dates.py) and the degrees listed in the parsed profile.

How the rules enter the score: as penalties on the similarity score, not
as more terms of the weighted sum (ml/late_fusion.py). A requirement only
matters for an offer whose content is relevant: meeting the degree of an
unrelated job does not make it a better match. With penalty strengths
alpha_r:

    factor = 1 - sum_r alpha_r * (1 - rule_r)          score = S * factor

A perfect fit keeps S; a full mismatch on one rule removes alpha_r of it.

Unknown on either side (no requirement, no dates, no recognized degree):
the rule returns None and costs nothing. Missing data is not evidence of a
bad match.

Experience score, for an offer range [lo, hi] and y years of experience:

    lo <= y <= hi      1
    y < lo             (y + 1) / (lo + 1)            underqualified
    y > hi             sqrt((hi + 1) / (y + 1))      overqualified

The penalty depends on the ratio, not the difference: one missing year
matters more for a two-year requirement than for a ten-year one. The +1
keeps the ratio defined for a beginner (y = 0). Overqualification is
penalized half as much in log terms (the square root): a senior profile on a
junior offer is a weaker mismatch than the reverse, since the candidate can
do the job, but is less likely to want it or be hired for it.

Education score, on an ordinal scale of levels (EDUCATION_LEVELS):

    candidate >= required      1
    candidate <  required      max(0, 1 - 0.25 * missing levels)

There is no overqualification penalty: in the Tunisian market graduates
often apply below their degree, and recruiters rarely reject them for it.
"""
from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache

# ---------------------------------------------------------------- shared

def fold(text: str) -> str:
    """Lowercase, remove accents, normalize apostrophes and spaces."""
    text = unicodedata.normalize("NFKD", text.replace("’", "'"))
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(text.lower().split())


# ---------------------------------------------------------------- experience

@dataclass(frozen=True)
class YearsRange:
    lo: float
    hi: float          # math.inf: no upper bound

    def label(self) -> str:
        if math.isinf(self.hi):
            return f"{self.lo:g}+ yrs"
        return f"{self.lo:g}-{self.hi:g} yrs"


# Keejob's categories. "Aucune expérience" is read as up to one year: an offer
# open to beginners does not reject a candidate with a few months of
# internships.
_EXPERIENCE_CATEGORIES = {
    "aucune experience": YearsRange(0, 1),
    "moins d'un an": YearsRange(0, 1),
    "debutant": YearsRange(0, 1),
}


@lru_cache(maxsize=256)
def parse_experience(value: str | None) -> YearsRange | None:
    """Years range required by an offer, or None when unknown.

    Handles Keejob's categories and generic forms, for other sources:
    "Entre 2 et 5 ans", "2 à 5 ans", "Plus que 10 ans", "plus de 3 ans",
    "3 ans", "Moins de 2 ans".
    """
    if not value:
        return None
    v = fold(value)
    if v in _EXPERIENCE_CATEGORIES:
        return _EXPERIENCE_CATEGORIES[v]
    numbers = [float(n.replace(",", ".")) for n in re.findall(r"\d+(?:[.,]\d+)?", v)]
    if not numbers or not re.search(r"\b(ans?|annees?|years?|yrs?)\b", v):
        return None
    if len(numbers) >= 2:
        lo, hi = sorted(numbers[:2])
        return YearsRange(lo, hi)
    n = numbers[0]
    if re.search(r"\b(plus|more|over|au moins|at least|minimum)\b", v):
        return YearsRange(n, math.inf)
    if re.search(r"\b(moins|less|under|maximum)\b", v):
        return YearsRange(0, n)
    return YearsRange(n, math.inf)       # "3 ans": at least three years


def experience_score(years: float | None, required: YearsRange | None) -> float | None:
    """Fit of the candidate's years with the offer's range, in [0, 1]; None if unknown."""
    if years is None or required is None:
        return None
    years = max(0.0, float(years))
    if years < required.lo:
        return (years + 1) / (required.lo + 1)
    if years > required.hi:
        return math.sqrt((required.hi + 1) / (years + 1))
    return 1.0


# ---------------------------------------------------------------- education

# Ordinal scale of the Tunisian system. Vocational training (CAP, BTP) sits
# between secondary school and the baccalaureate: it is entered before the
# Bac, and the BTS that follows it is a Bac + 2.
EDUCATION_LEVELS = {
    0: "Primary",
    1: "Secondary",
    2: "Vocational",
    3: "Bac",
    4: "Bac+1",
    5: "Bac+2",
    6: "Bac+3",
    7: "Bac+4",
    8: "Bac+5",
    9: "Doctorate",
}
EDUCATION_STEP = 0.25        # score lost per missing level

_OFFER_LEVELS = {
    "primaire": 0,
    "secondaire": 1,
    "formations professionnelles": 2,
    "formation professionnelle": 2,
    "bac": 3,
    "doctorat": 9,
}


@lru_cache(maxsize=256)
def parse_offer_education(value: str | None) -> int | None:
    """Education level required by an offer ("Bac + 3" -> 6), or None when unknown."""
    if not value:
        return None
    v = fold(value)
    m = re.fullmatch(r"bac\s*\+\s*(\d)", v)
    if m:
        return min(3 + int(m.group(1)), 8)
    return _OFFER_LEVELS.get(v)


# Degree patterns in CVs (French and English), checked in order: the first
# pattern that matches gives the level of one education entry. Order matters:
# "bachelor" must be tested before "bac", and an ISET (which awards the
# Licence appliquée) before the generic "engineering".
_DEGREE_PATTERNS: list[tuple[int, re.Pattern]] = [(level, re.compile(p)) for level, p in [
    (9, r"\b(doctorat|doctorate|ph\.?\s?d)\b"),
    (8, r"\b(master|mastere|msc|mba)\b"),
    (8, r"\b(ingenieur|engineer)\b|engineering (degree|cycle|diploma)|cycle (d'?\s?)?ingenieur"),
    (7, r"\bmaitrise\b"),
    (6, r"\biset\b"),
    (8, r"\bengineering\b"),
    (6, r"\b(licence|license|bachelor'?s?|bsc|b\.sc)\b"),
    (5, r"\b(bts|dut|deug|bac\s*\+\s*2)\b|technicien superieur"),
    (3, r"\b(baccalaureat|baccalaureate|bac)\b|high school diploma"),
    (2, r"\b(btp|cap|cfp)\b|formation professionnelle|technician|technicien"),
    (1, r"\b(secondaire|secondary|lycee)\b"),
]]


def degree_level(entry: str) -> int | None:
    """Level of one education entry of a CV, or None when no degree is recognized."""
    text = fold(entry)
    m = re.search(r"bac\s*\+\s*(\d)", text)
    if m:
        return min(3 + int(m.group(1)), 8)
    for level, pattern in _DEGREE_PATTERNS:
        if pattern.search(text):
            return level
    return None


def candidate_education_level(education: list[str] | None) -> int | None:
    """Highest degree level found in the CV's education entries, or None."""
    levels = [lv for e in education or [] if (lv := degree_level(e)) is not None]
    return max(levels) if levels else None


def education_score(candidate: int | None, required: int | None) -> float | None:
    """Fit of the candidate's level with the offer's requirement, in [0, 1]; None if unknown."""
    if candidate is None or required is None:
        return None
    return max(0.0, 1.0 - EDUCATION_STEP * max(0, required - candidate))


# ---------------------------------------------------------------- per offer

RULE_FIELDS = ("experience", "education")


def check_penalties(penalties: dict[str, float]) -> dict[str, float]:
    """Validate penalty strengths: known rules, each in [0, 1], summing to at
    most 1, so the factor stays in [0, 1]."""
    unknown = set(penalties) - set(RULE_FIELDS)
    if unknown:
        raise ValueError(f"unknown rules: {sorted(unknown)}")
    if any(not 0 <= a <= 1 for a in penalties.values()) or sum(penalties.values()) > 1 + 1e-9:
        raise ValueError("rule penalties must be in [0, 1] and sum to at most 1")
    return penalties

@dataclass
class RuleMatch:
    """Inputs and scores of the two rules for one offer, for explanations."""
    years: float | None
    required_years: YearsRange | None
    experience: float | None
    level: int | None
    required_level: int | None
    education: float | None

    def scores(self) -> dict[str, float]:
        """The rule components that are known, as late-fusion fields."""
        return {f: s for f, s in (("experience", self.experience),
                                  ("education", self.education)) if s is not None}

    def losses(self, penalties: dict[str, float]) -> dict[str, float]:
        """Share of the similarity score each known rule removes: alpha * (1 - rule)."""
        return {f: penalties.get(f, 0) * (1 - s) for f, s in self.scores().items()}

    def factor(self, penalties: dict[str, float]) -> float:
        """Multiplier applied to the similarity score, in [0, 1]."""
        return 1 - sum(self.losses(penalties).values())

    def describe(self, penalties: dict[str, float] | None = None) -> str:
        """One line for the CLI: 'exp 3.7 vs 2-5 yrs; edu Bac+5 vs Bac+3',
        with each rule's score and the share it removes when penalties are given."""
        losses = self.losses(penalties) if penalties else {}

        def cost(field: str, score: float) -> str:
            return f" ({score:.2f}, -{100 * losses[field]:.1f}%)" if field in losses else ""

        exp = "exp ?" if self.experience is None else \
            f"exp {self.years:.1f} vs {self.required_years.label()}" + \
            cost("experience", self.experience)
        edu = "edu ?" if self.education is None else \
            f"edu {EDUCATION_LEVELS[self.level]} vs {EDUCATION_LEVELS[self.required_level]}" + \
            cost("education", self.education)
        return f"{exp}; {edu}"


def match_rules(years: float | None, level: int | None,
                experience_value: str | None, education_value: str | None) -> RuleMatch:
    """Apply both rules to one candidate-offer pair."""
    required_years = parse_experience(experience_value)
    required_level = parse_offer_education(education_value)
    return RuleMatch(years=years, required_years=required_years,
                     experience=experience_score(years, required_years),
                     level=level, required_level=required_level,
                     education=education_score(level, required_level))
