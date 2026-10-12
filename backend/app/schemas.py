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


class RecommendationOut(BaseModel):
    offer_id: int
    title: str
    company: str | None
    city: str | None
    contract_type: str | None
    language: str | None
    url: str | None
    score: float = Field(description="Cosine similarity between the CV and the offer, in [-1, 1]")


class AppliedFilters(BaseModel):
    languages: list[str] | None          # None: language filters off
    cities: list[str]
    contract_types: list[str]
    min_score: float | None


class RecommendationsOut(BaseModel):
    candidate_id: int
    model: str                           # full Hugging Face model name
    fusion: str                          # "early"; "late" is added with late fusion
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