/**
 * Types of the FastAPI responses: a mirror of backend/app/schemas.py.
 *
 * schemas.py is the contract between the backend and this front end. When a
 * schema changes there, the matching interface changes here; the names are
 * kept identical (snake_case) so the two files can be compared line by line.
 */

export type CandidateStatus = 'processing' | 'ready' | 'failed';
/** While processing: the step reached by the background task. */
export type ProcessingStage = 'queued' | 'reading' | 'understanding' | 'embedding';
export type Fusion = 'early' | 'late' | 'hybrid';
export type SkillsMode = 'cosine' | 'coverage';
export type FeedbackAction = 'like' | 'dismiss' | 'save' | 'unsave' | 'open';
/** Every event of the log: the interface's actions, plus the undo the server writes. */
export type EventAction = FeedbackAction | 'undo';

/** A signed-in account (GET /auth/me). */
export interface UserOut {
  id: number;
  email: string;
  role: 'candidate' | 'admin';
  /** Interface language; null: follow the browser. */
  language: 'fr' | 'en' | null;
  created_at: string;
}

export interface Health {
  status: string;
  postgres: string;
  pgvector: string | null;
  models: string[];
}

/** A position. start null: no dates; a start with end null: still there. */
export interface ExperienceOut {
  /** '' for dates found in the CV that the server could not attach to a job. */
  title: string;
  company: string | null;
  start: string | null;
  end: string | null;
}

/** A date range of professional experience, as 'YYYY-MM'; end null means "present". */
export interface Period {
  start: string;
  end: string | null;
}

export interface CandidateSummary {
  id: number;
  cv_key: string;
  source: string;
  status: CandidateStatus;
  stage: ProcessingStage | null;
  error: string | null;
  title: string | null;
  language: string | null;
  location: string | null;
  years_of_experience: number | null;
}

export interface CandidateDetail extends CandidateSummary {
  skills: string[];
  experiences: ExperienceOut[];
  experience_periods: Period[];
  education: string[];
  languages: string[];
  language_codes: string[];
  readable_languages: string[];
  summary: string | null;
  experience_text: string | null;
}

export interface ProfileUpdate {
  title: string | null;
  location: string | null;
  skills: string[];
  experiences: ExperienceOut[];
  education: string[];
  languages: string[];
}

export interface FieldScoreOut {
  field: 'skills' | 'description' | 'title';
  similarity: number;
  weight: number;
  contribution: number;
}

export interface SkillOut {
  skill: string;
  via: 'list' | 'text' | 'vector' | null;
  cv_skill: string | null;
}

export interface SkillsOut {
  coverage: number;
  matched: SkillOut[];
  missing: SkillOut[];
  matched_nice: SkillOut[];
  missing_nice: SkillOut[];
}

export interface ExperienceRuleOut {
  candidate_years: number;
  min_years: number;
  max_years: number | null;
  fit: number;
  penalty: number;
}

export interface EducationRuleOut {
  candidate_level: string;
  required_level: string;
  fit: number;
  penalty: number;
}

export interface RequirementsOut {
  experience: ExperienceRuleOut | null;
  education: EducationRuleOut | null;
}

/** One language the offer asks for, against the languages the candidate reads. */
export interface LanguageNeedOut {
  code: string;                   // ISO 639-1
  candidate_reads: boolean;
  /** Not Arabic, French or English: the ranking hides such offers from candidates who do not read it. */
  blocking: boolean;
}

/** Practical facts about the job; null when the offer does not say. */
export interface OfferDetailsOut {
  sector: string | null;
  work_mode: string | null;       // as published: "Sur site", "Hybride", "À distance"…
  salary: string | null;          // as published
  published_at: string | null;    // ISO date
  closes_at: string | null;       // ISO date
  languages: LanguageNeedOut[];   // empty when the offer lists none
  description: string | null;     // paragraphs separated by newlines
}

export interface RecommendationOut {
  offer_id: number;
  title: string;
  company: string | null;
  city: string | null;
  contract_type: string | null;
  language: string | null;
  url: string | null;
  score: number;
  base_score: number | null;
  /** Hybrid: the per-CV normalized score that orders the offers (score stays the absolute one). */
  rank_score?: number | null;
  /** Hybrid: TF-IDF cosine between the CV and the offer. */
  keyword_score?: number | null;
  breakdown: FieldScoreOut[] | null;
  skills: SkillsOut | null;
  requirements: RequirementsOut | null;
  details?: OfferDetailsOut | null;
}

export interface AppliedFilters {
  languages: string[] | null;
  cities: string[];
  contract_types: string[];
  min_score: number | null;
}

export interface RecommendationsOut {
  candidate_id: number;
  model: string;
  fusion: Fusion;
  skills_mode: SkillsMode | null;
  weights: Record<string, number> | null;
  /** Hybrid: weight of the TF-IDF term in the ordering. */
  keyword_weight?: number | null;
  penalties: Record<string, number> | null;
  k: number;
  filters: AppliedFilters;
  items: RecommendationOut[];
}

export interface FeedbackIn {
  offer_id: number;
  action: FeedbackAction;
  position?: number | null;
  score?: number | null;
}

export interface FeedbackOut {
  id: number;
  candidate_id: number;
  offer_id: number;
  action: EventAction;
  /** For an undo: the event it cancels. */
  undoes: number | null;
  created_at: string;
}

export interface SavedOfferOut {
  offer_id: number;
  title: string;
  company: string | null;
  city: string | null;
  contract_type: string | null;
  url: string | null;
  is_active: boolean;
  saved_at: string;
}

export interface LikedOfferOut {
  offer_id: number;
  title: string;
  company: string | null;
  city: string | null;
  contract_type: string | null;
  url: string | null;
  is_active: boolean;
  liked_at: string;
}

export interface FacetValue {
  value: string;
  count: number;
}

export interface FacetsOut {
  cities: FacetValue[];
  contract_types: FacetValue[];
}

export interface RankConfigOut {
  model: string;
  fusion: Fusion;
  skills: SkillsMode;
  rules: boolean;
}

/** The frozen ground truth the lab scores its rankings against (qrels.json). */
export interface GroundTruthOut {
  frozen_at: string | null;
  /** cv_key of every judged CV. */
  cvs: string[];
  catalog_max_id: number | null;
}

export interface AdminConfigOut {
  candidate_config: RankConfigOut;
  models: Record<string, string>;
  embedded_models: string[];
  /** null: no qrels.json on the server. */
  ground_truth: GroundTruthOut | null;
}

/** Filters of the candidate deck. */
export interface DeckQuery {
  k?: number;
  city?: string[];
  contract?: string[];
  min_score?: number | null;
}

/** Everything the admin lab can choose. */
export interface LabQuery extends DeckQuery {
  model: string;
  fusion: Fusion;
  skills: SkillsMode;
  rules: boolean;
  catalog?: LabCatalog;
}

// ---------- Admin lab: ground truth and online signals ----------

/** How a lab ranking scores against the frozen ground truth of its CV. */
export interface LabEvaluationOut {
  cv_key: string;
  frozen_at: string | null;
  catalog: LabCatalog;
  /** True when the ranking is the evaluation's: frozen catalogue, language filters on, no other filter. */
  comparable: boolean;
  relevant_from: number;
  judged_offers: number;
  relevant_offers: number;
  /** P@k, R@k, NDCG@k, judged@k, MRR@10; null when no judged offer of the CV is relevant. */
  metrics: Record<string, number> | null;
}

/** live: the active offers; frozen: the catalogue the annotators judged. */
export type LabCatalog = 'live' | 'frozen';

export interface LabRecommendationsOut extends RecommendationsOut {
  /** Annotators' label (0-3) of each judged offer shown, keyed by offer id. */
  labels: Record<string, number>;
  /** null: not a test-set CV, or no qrels.json on the server. */
  evaluation: LabEvaluationOut | null;
}

/** A proportion with its 95 % Wilson interval. */
export interface RateOut {
  value: number;
  low: number;
  high: number;
}

export interface ReactionStatsOut {
  /** null: every configuration together. */
  config: RankConfigOut | null;
  candidates: number;
  swiped: number;
  likes: number;
  dismisses: number;
  saves: number;
  opens: number;
  like_rate: RateOut | null;
  dismiss_rate: RateOut | null;
  save_rate: RateOut | null;
  mean_like_position: number | null;
}

export interface ReactionsOut {
  total: ReactionStatsOut;
  configs: ReactionStatsOut[];
}

// ---------- Admin lab: catalogue refreshes ----------

export type RefreshStatus = 'running' | 'ok' | 'partial' | 'failed';

export interface RefreshStepOut {
  /** scrape, expire, clean, load, skills, load_skills, embed:<model> */
  name: string;
  status: 'ok' | 'failed' | 'skipped';
  seconds: number | null;
}

export interface RefreshRunOut {
  id: number;
  trigger: 'manual' | 'schedule';
  status: RefreshStatus;
  started_at: string;
  finished_at: string | null;
  /** null while running. */
  seconds: number | null;
  /** Offer pages saved; null when the scrape step did not run. */
  fetched: number | null;
  fetch_errors: number | null;
  left_for_next_run: number | null;
  new_offers: number | null;
  expired: number | null;
  reactivated: number | null;
  /** Open, non-duplicate offers after the run. */
  open_offers: number | null;
  /** Of which embedded with the main model, i.e. shown to candidates. */
  open_embedded: number | null;
  steps: RefreshStepOut[];
  error: string | null;
}

export interface RefreshRunsOut {
  schedule: { hour: number; minute: number; timezone: string; models: string[] };
  totals: {
    runs: number;
    ok: number;
    partial: number;
    failed: number;
    running: number;
    fetched: number;
    fetch_errors: number;
    page_success_rate: RateOut | null;
    last_success_at: string | null;
    median_seconds: number | null;
  };
  /** Most recent first. */
  runs: RefreshRunOut[];
}
