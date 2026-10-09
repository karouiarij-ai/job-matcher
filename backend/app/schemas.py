"""Response schemas of the API: the contract between the backend and the Angular front end.

They are defined here rather than imported from processing.cv_parse: the
parser's CandidateProfile is an internal format (it carries parse_meta,
debugging information), while these schemas are what the front end relies on.
Each side can then change without breaking the other.
"""
from pydantic import BaseModel, Field
from typing import Literal

class ExperienceOut(BaseModel):
    title: str
    company: str | None = None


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