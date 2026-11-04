"""Response schemas of the API: the contract between the backend and the Angular front end.

They are defined here rather than imported from processing.cv_parse: the
parser's CandidateProfile is an internal format (it carries parse_meta,
debugging information), while these schemas are what the front end relies on.
Each side can then change without breaking the other.
"""
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Month = Annotated[str, StringConstraints(pattern=r"^(19|20)\d{2}-(0[1-9]|1[0-2])$")]
Item = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]

def _check_dates(start: str | None, end: str | None) -> None:
    """end None means 'present'; an end needs a start and cannot be before it."""
    if end is not None and (start is None or end < start):   # 'YYYY-MM' strings sort like dates
        raise ValueError("end is before start" if start else "end without a start")


class ExperienceOut(BaseModel):
    """A position. start None: no dates; a start with end None: still there."""
    title: str                           # "" for dates found in the CV but not linked to a job
    company: str | None = None
    start: Month | None = None
    end: Month | None = None

class Period(BaseModel):
    """A date range of professional experience, as 'YYYY-MM'; end None means 'present'."""
    start: Month
    end: Month | None = None

    @model_validator(mode="after")
    def _ordered(self):
        _check_dates(self.start, self.end)
        return self

class CandidateSummary(BaseModel):
    """One line of the candidate list."""
    id: int
    cv_key: str
    source: str
    status: Literal["processing", "ready", "failed"]
    stage: Literal["queued", "reading", "understanding", "embedding"] | None = Field(
        None, description="While processing: the step reached; None otherwise")
    error: str | None
    title: str | None
    language: str | None                 # language the CV is written in
    location: str | None
    years_of_experience: float | None


class CandidateDetail(CandidateSummary):
    """Full profile, as shown on the profile review screen."""
    skills: list[str]
    experiences: list[ExperienceOut]
    experience_periods: list[Period]     # the dated positions' ranges, kept for older clients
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


class LanguageNeedOut(BaseModel):
    """One language the offer asks for, against the languages the candidate reads."""
    code: str                            # ISO 639-1: ar, fr, en, de, it, es, pt, ru, tr, nl, zh
    candidate_reads: bool
    blocking: bool = Field(description="Any language other than Arabic, French and English: offers "
                                       "asking for it are hidden from candidates who do not read it")


class OfferDetailsOut(BaseModel):
    """Practical facts about the job shown on a match card; None when the offer does not say."""
    sector: str | None
    work_mode: str | None                # as published, e.g. "Sur site", "Hybride", "À distance"
    salary: str | None                   # as published; None when not disclosed
    published_at: date | None
    closes_at: date | None               # the offer's validity date
    languages: list[LanguageNeedOut]     # empty when the offer does not list any
    description: str | None              # full text, paragraphs separated by newlines


class RecommendationOut(BaseModel):
    offer_id: int
    title: str
    company: str | None
    city: str | None
    contract_type: str | None
    language: str | None
    url: str | None
    score: float = Field(description="Early fusion: cosine similarity in [-1, 1]. Late fusion and "
                                     "hybrid: weighted field similarities, lowered by the requirement "
                                     "penalties")
    base_score: float | None = Field(None, description="Late fusion and hybrid with rules: score before penalties")
    rank_score: float | None = Field(None, description="Hybrid: the per-CV normalized score that orders "
                                                       "the offers (relative to the CV's best offer)")
    keyword_score: float | None = Field(None, description="Hybrid: TF-IDF cosine between the CV and the offer")
    breakdown: list[FieldScoreOut] | None = None     # late fusion only
    skills: SkillsOut | None = None                  # when explanations are requested
    requirements: RequirementsOut | None = None      # when explanations are requested
    details: OfferDetailsOut | None = None           # when explanations are requested


class AppliedFilters(BaseModel):
    languages: list[str] | None          # None: language filters off
    cities: list[str]
    contract_types: list[str]
    min_score: float | None


class RecommendationsOut(BaseModel):
    candidate_id: int
    model: str                           # full Hugging Face model name
    fusion: Literal["early", "late", "hybrid"]
    skills_mode: Literal["cosine", "coverage"] | None    # late fusion: how the skills field is scored
    weights: dict[str, float] | None     # late fusion field weights (of the displayed score)
    keyword_weight: float | None = None  # hybrid: weight of the TF-IDF term in the ordering
    penalties: dict[str, float] | None   # requirement penalties applied to the score
    k: int
    filters: AppliedFilters
    items: list[RecommendationOut]

class ExperienceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    company: ShortText | None = None
    start: Month | None = None           # None: no dates for this position
    end: Month | None = None             # None with a start: still there

    @model_validator(mode="after")
    def _ordered(self):
        _check_dates(self.start, self.end)
        return self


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

# ---------- Reactions ----------

Action = Literal["like", "dismiss", "save", "unsave", "open"]
# Actions that take a card off the deck: it is not recommended again. They
# are also the ones a candidate can undo (POST .../feedback/{id}/undo).
SWIPE_ACTIONS = ("like", "dismiss", "save")
# Every event of the log: the interface's actions, plus the undo the server writes.
EventAction = Literal["like", "dismiss", "save", "unsave", "open", "undo"]


class FeedbackIn(BaseModel):
    """One reaction to a recommended offer, as sent by the interface."""
    model_config = ConfigDict(extra="forbid")
    offer_id: int
    action: Action
    position: int | None = Field(None, ge=1, description="Rank of the card when it was shown")
    score: float | None = Field(None, ge=-1, le=1, description="Match score when it was shown")


class FeedbackOut(BaseModel):
    id: int
    candidate_id: int
    offer_id: int
    action: EventAction
    undoes: int | None = Field(None, description="For an undo: the event it cancels")
    created_at: datetime


class SavedOfferOut(BaseModel):
    """An offer the candidate saved and did not unsave since."""
    offer_id: int
    title: str
    company: str | None
    city: str | None
    contract_type: str | None
    url: str | None
    is_active: bool                      # False once the offer has expired
    saved_at: datetime


class LikedOfferOut(BaseModel):
    """An offer the candidate liked, so it can be found again after leaving the deck."""
    offer_id: int
    title: str
    company: str | None
    city: str | None
    contract_type: str | None
    url: str | None
    is_active: bool
    liked_at: datetime


# ---------- Filters and admin ----------

class FacetValue(BaseModel):
    value: str
    count: int


class FacetsOut(BaseModel):
    """Values the filters can take, with the number of active offers for each."""
    cities: list[FacetValue]
    contract_types: list[FacetValue]


class RankConfigOut(BaseModel):
    model: str                           # alias, e.g. "main"
    fusion: Literal["early", "late", "hybrid"]
    skills: Literal["cosine", "coverage"]
    rules: bool


class GroundTruthOut(BaseModel):
    """The frozen ground truth the lab scores its rankings against (qrels.json)."""
    frozen_at: str | None
    cvs: list[str]                       # cv_key of every judged CV
    catalog_max_id: int | None           # None: no frozen catalogue recorded


class AdminConfigOut(BaseModel):
    """What the admin lab can choose from, and the candidate interface's configuration."""
    candidate_config: RankConfigOut
    models: dict[str, str]               # alias -> full Hugging Face name
    embedded_models: list[str]           # aliases with candidate embeddings in the database
    ground_truth: GroundTruthOut | None = None   # None: no qrels.json on the server


# ---------- Admin lab: ground truth and online signals ----------

class LabEvaluationOut(BaseModel):
    """How a lab ranking scores against the frozen ground truth of its CV."""
    cv_key: str
    frozen_at: str | None                # when qrels.json was frozen
    catalog: Literal["frozen", "live"]   # frozen: the catalogue the annotators judged
    comparable: bool = Field(description="True when the ranking is the evaluation's: frozen "
                                         "catalogue, language filters on, no other filter")
    relevant_from: int                   # labels from this value count as relevant
    judged_offers: int                   # offers judged for this CV
    relevant_offers: int                 # of which relevant
    metrics: dict[str, float] | None = Field(
        description="P@k, R@k, NDCG@k, judged@k and MRR@10 of this ranking; None when no "
                    "judged offer of the CV is relevant (the CV is left out of the evaluation)")


class LabRecommendationsOut(RecommendationsOut):
    """A lab ranking: the candidate's recommendations, plus the ground truth when it exists."""
    labels: dict[int, int] = Field(default_factory=dict,
                                   description="Annotators' label (0-3) of each judged offer shown")
    evaluation: LabEvaluationOut | None = None   # None: not a test-set CV, or no qrels.json


class RateOut(BaseModel):
    """A proportion with its 95 % Wilson interval (sound for small counts)."""
    value: float
    low: float
    high: float


class ReactionStatsOut(BaseModel):
    """Reactions still in effect (undone ones left out), for one configuration or overall."""
    config: RankConfigOut | None         # None: every configuration together
    candidates: int                      # candidates who reacted
    swiped: int                          # cards taken off the deck: likes + dismisses + saves
    likes: int
    dismisses: int
    saves: int
    opens: int
    like_rate: RateOut | None            # likes / swiped; None when nothing was swiped
    dismiss_rate: RateOut | None
    save_rate: RateOut | None
    mean_like_position: float | None     # average rank of the liked cards when shown


class ReactionsOut(BaseModel):
    total: ReactionStatsOut
    configs: list[ReactionStatsOut]      # most swiped first


# ---------- Admin lab: catalogue refreshes ----------

class RefreshStepOut(BaseModel):
    name: str                            # scrape, expire, clean, load, skills, load_skills, embed:<model>
    status: Literal["ok", "failed", "skipped"]
    seconds: float | None = None


class RefreshRunOut(BaseModel):
    """One run of the refresh pipeline (scripts/refresh_offers.py)."""
    id: int
    trigger: Literal["manual", "schedule"]
    status: Literal["running", "ok", "partial", "failed"]
    started_at: datetime
    finished_at: datetime | None
    seconds: int | None                  # None while running
    fetched: int | None                  # offer pages saved; None when the scrape step did not run
    fetch_errors: int | None
    left_for_next_run: int | None        # newly listed offers beyond --max-new
    new_offers: int | None               # offers inserted into the database
    expired: int | None
    reactivated: int | None
    open_offers: int | None              # open, non-duplicate offers after the run
    open_embedded: int | None            # of which embedded with the main model (shown to candidates)
    steps: list[RefreshStepOut]
    error: str | None                    # the run's error, else the first failed step's


class RefreshScheduleOut(BaseModel):
    hour: int
    minute: int
    timezone: str
    models: list[str]


class RefreshTotalsOut(BaseModel):
    runs: int
    ok: int
    partial: int
    failed: int
    running: int
    fetched: int
    fetch_errors: int
    page_success_rate: RateOut | None    # fetched / (fetched + fetch_errors), Wilson interval
    last_success_at: datetime | None
    median_seconds: float | None         # median duration of the finished runs


class RefreshRunsOut(BaseModel):
    schedule: RefreshScheduleOut
    totals: RefreshTotalsOut             # over the listed runs
    runs: list[RefreshRunOut]            # most recent first


# ---------------------------------------------------------------- accounts

class RegisterIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=128)
    language: Literal["fr", "en"] | None = None


class LoginIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=128)


class UserOut(BaseModel):
    id: int
    email: str
    role: Literal["candidate", "admin"]
    language: Literal["fr", "en"] | None = Field(description="Interface language; null: follow the browser")
    created_at: datetime


class UserUpdate(BaseModel):
    language: Literal["fr", "en"] | None
