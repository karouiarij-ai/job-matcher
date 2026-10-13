"""Response schemas of the API: the contract between the backend and the Angular front end.

They are defined here rather than imported from processing.cv_parse: the
parser's CandidateProfile is an internal format (it carries parse_meta,
debugging information), while these schemas are what the front end relies on.
Each side can then change without breaking the other.
"""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Month = Annotated[str, StringConstraints(pattern=r"^(19|20)\d{2}-(0[1-9]|1[0-2])$")]
Item = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]

class ExperienceOut(BaseModel):
    title: str
    company: str | None = None

class Period(BaseModel):
    """A date range of professional experience, as 'YYYY-MM'; end None means 'present'."""
    start: Month
    end: Month | None = None

    @model_validator(mode="after")
    def _ordered(self):
        if self.end is not None and self.end < self.start:   # 'YYYY-MM' strings sort like dates
            raise ValueError("end is before start")
        return self

class CandidateSummary(BaseModel):
    """One line of the candidate list."""
    id: int
    cv_key: str
    source: str
    status: Literal["processing", "ready", "failed"]
    error: str | None
    title: str | None
    language: str | None                 # language the CV is written in
    location: str | None
    years_of_experience: float | None


class CandidateDetail(CandidateSummary):
    """Full profile, as shown on the profile review screen."""
    skills: list[str]
    experiences: list[ExperienceOut]
    experience_periods: list[Period]     # edited, or found in the experience section
    education: list[str]
    languages: list[str]                 # as written in the CV
    language_codes: list[str]            # ISO 639-1
    readable_languages: list[str]        # spoken + CV written language; drives the language filters
    summary: str | None
    experience_text: str | None


class FieldScoreOut(BaseModel):
    """One field of late fusion: its similarity, effective weight and part of the score."""
    field: Literal["skills", "description", "title"]
    similarity: float
    weight: float                        # after redistribution of missing fields; weights sum to 1
    contribution: float                  # weight * similarity


class SkillOut(BaseModel):
    skill: str                           # the offer's skill, as written in the offer
    via: Literal["list", "text", "vector"] | None = Field(
        description="How the CV covers it: its skill list, its text, or a close skill; None if missing")
    cv_skill: str | None                 # the CV skill that matched ('list' and 'vector')


class SkillsOut(BaseModel):
    """Matched and missing skills of the offer, required and nice-to-have."""
    coverage: float = Field(description="Weighted, smoothed share of the offer's skills the CV covers")
    matched: list[SkillOut]
    missing: list[SkillOut]
    matched_nice: list[SkillOut]
    missing_nice: list[SkillOut]


class ExperienceRuleOut(BaseModel):
    candidate_years: float
    min_years: float
    max_years: float | None              # None: no upper bound ("Plus que 10 ans")
    fit: float = Field(description="1 inside the range, lower below or above it")
    penalty: float = Field(description="Share of the score removed by this rule (0 when not applied)")


class EducationRuleOut(BaseModel):
    candidate_level: str                 # e.g. "Bac+3"
    required_level: str
    fit: float = Field(description="1 when the candidate's level meets the requirement")
    penalty: float = Field(description="Share of the score removed by this rule (0 when not applied)")


class RequirementsOut(BaseModel):
    """The offer's requirements against the profile; a rule is None when either side is unknown."""
    experience: ExperienceRuleOut | None
    education: EducationRuleOut | None


class RecommendationOut(BaseModel):
    offer_id: int
    title: str
    company: str | None
    city: str | None
    contract_type: str | None
    language: str | None
    url: str | None
    score: float = Field(description="Early fusion: cosine similarity in [-1, 1]. Late fusion: "
                                     "weighted field similarities, lowered by the requirement penalties")
    base_score: float | None = Field(None, description="Late fusion with rules: score before penalties")
    breakdown: list[FieldScoreOut] | None = None     # late fusion only
    skills: SkillsOut | None = None                  # when explanations are requested
    requirements: RequirementsOut | None = None      # when explanations are requested


class AppliedFilters(BaseModel):
    languages: list[str] | None          # None: language filters off
    cities: list[str]
    contract_types: list[str]
    min_score: float | None


class RecommendationsOut(BaseModel):
    candidate_id: int
    model: str                           # full Hugging Face model name
    fusion: Literal["early", "late"]
    skills_mode: Literal["cosine", "coverage"] | None    # late fusion: how the skills field is scored
    weights: dict[str, float] | None     # late fusion field weights
    penalties: dict[str, float] | None   # requirement penalties applied to the score
    k: int
    filters: AppliedFilters
    items: list[RecommendationOut]

class ExperienceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    company: ShortText | None = None


class ProfileUpdate(BaseModel):
    """Fields the candidate can correct on the review screen.

    The whole editable profile is sent (PUT replaces it). Server-owned fields
    (status, cv_key, source, error) and the verbatim CV texts are not part of
    it: sending them is rejected (extra="forbid") rather than silently ignored.
    Limits match the parser's (60 skills, 10 degrees, 10 languages, 60 characters per item).
    """
    model_config = ConfigDict(extra="forbid")
    title: ShortText | None
    location: ShortText | None
    skills: list[Item] = Field(max_length=60)
    experiences: list[ExperienceIn] = Field(max_length=30)
    education: list[Item] = Field(max_length=10)
    languages: list[Item] = Field(max_length=10)
    experience_periods: list[Period] = Field(max_length=30)