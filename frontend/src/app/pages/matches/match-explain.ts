import {
  EducationRuleOut,
  ExperienceRuleOut,
  FieldScoreOut,
  RecommendationOut,
  SkillOut,
  SkillsMode,
  SkillsOut,
} from '../../core/api/models';
import { formatNumber, t } from '../../core/i18n/language';

/**
 * What a match card says about one offer, computed from the API response.
 *
 * Pure functions, kept apart from the components so that every number a
 * candidate reads on a card can be tested against the backend's formulas:
 *
 *   base  = sum_k w_k * sim_k                       (late fusion, ml/late_fusion.py)
 *   score = base * (1 - sum_r alpha_r * (1 - fit_r)) (requirement penalties, ml/rules.py)
 *
 * The card never shows a percentage. Late-fusion scores are weighted
 * cosines and smoothed coverages: an excellent match scores about 0.6, so
 * "62 %" would read as a mediocre offer. The score is shown out of 100 as a
 * relative measure, and the ring shows what it is made of.
 */

export type Field = FieldScoreOut['field'];
export type SegmentKind = Field | 'overall' | 'penalty';

/** One arc of the score ring, as fractions of the full circle. */
export interface Segment {
  kind: SegmentKind;
  from: number;
  to: number;
}

/** Below this, a penalty is a rounding artefact and gets no arc. */
const MIN_ARC = 0.004;

const clamp01 = (v: number) => Math.min(1, Math.max(0, v));

/** The score out of 100, as shown in the middle of the ring. */
export function points(value: number): number {
  return Math.round(clamp01(value) * 100);
}

/** The score before penalties: base_score, else the sum of contributions, else the score. */
export function baseOf(rec: RecommendationOut): number {
  if (rec.base_score !== null) return rec.base_score;
  if (rec.breakdown?.length) return rec.breakdown.reduce((s, f) => s + f.contribution, 0);
  return rec.score;
}

/**
 * The arcs of the ring. The field arcs sum to the final score: each
 * contribution is scaled by score/base, since the penalties lower every
 * field in proportion. The penalty arc then covers what they removed, so the
 * ring reaches the score before penalties. Without a breakdown (early
 * fusion) there is a single arc.
 */
export function ringSegments(rec: RecommendationOut): Segment[] {
  const score = clamp01(rec.score);
  const base = clamp01(baseOf(rec));
  const segments: Segment[] = [];
  let at = 0;
  const fields = (rec.breakdown ?? []).filter((f) => f.contribution > 0);
  if (fields.length && base > 0) {
    const factor = score / base;
    for (const f of fields) {
      const to = Math.min(score, at + f.contribution * factor);
      segments.push({ kind: f.field, from: at, to });
      at = to;
    }
  } else if (score > 0) {
    segments.push({ kind: 'overall', from: 0, to: score });
    at = score;
  }
  if (base - at > MIN_ARC) segments.push({ kind: 'penalty', from: at, to: base });
  return segments;
}

// ---------------------------------------------------------------- breakdown

export interface BreakdownRow {
  field: Field;
  label: string;
  /** What the similarity of this field measures, in the candidate's words. */
  hint: string;
  /** Share of the score this field carries, as a whole percent of the weights. */
  weightPct: number;
  /** The field's similarity out of 100. */
  value: number;
}

export function fieldLabel(field: Field): string {
  return t(`explain.fields.${field}`);
}

export function fieldHint(field: Field, mode: SkillsMode | null): string {
  switch (field) {
    case 'skills':
      return t(mode === 'coverage' ? 'explain.hints.skillsCoverage' : 'explain.hints.skillsCosine');
    case 'description':
      return t('explain.hints.description');
    case 'title':
      return t('explain.hints.title');
  }
}

export function breakdownRows(rec: RecommendationOut, mode: SkillsMode | null): BreakdownRow[] {
  return (rec.breakdown ?? []).map((f) => ({
    field: f.field,
    label: fieldLabel(f.field),
    hint: fieldHint(f.field, mode),
    weightPct: Math.round(f.weight * 100),
    value: points(f.similarity),
  }));
}

/**
 * Points removed by the requirements, as the difference of the two rounded
 * scores: the card then always adds up (before - removed = shown score).
 */
export function penaltyPoints(rec: RecommendationOut): number {
  return Math.max(0, points(baseOf(rec)) - points(rec.score));
}

// ---------------------------------------------------------------- requirements

export type RuleState = 'meets' | 'below' | 'above';

export interface RuleLine {
  state: RuleState;
  text: string;
  /** True when this rule lowered the score (late fusion with rules). */
  lowered: boolean;
}

/** 3 -> "3", 3.7 -> "3.7" (or "3,7" in French), 1 -> "1". */
function num(v: number): string {
  return formatNumber(Number.isInteger(v) ? v : Math.round(v * 10) / 10, { maximumFractionDigits: 1 });
}

/** "at least 2 years", "up to 2 years", "3 years", "3 to 5 years" (or in French). */
export function rangeText(min: number, max: number | null): string {
  if (max === null) return min > 0 ? t('explain.range.atLeast', { count: min }) : t('explain.range.none');
  if (min === max) return t('common.years', { count: min });
  if (min <= 0) return t('explain.range.upTo', { count: max });
  return t('explain.range.between', { min: num(min), count: max });
}

export function experienceLine(rule: ExperienceRuleOut): RuleLine {
  const asked = t('explain.rules.asks', { what: rangeText(rule.min_years, rule.max_years) });
  const you = num(rule.candidate_years);
  const lowered = rule.penalty > 0;
  if (rule.candidate_years < rule.min_years) {
    return { state: 'below', text: `${asked} ${t('explain.rules.youHave', { value: you })}`, lowered };
  }
  if (rule.max_years !== null && rule.candidate_years > rule.max_years) {
    return { state: 'above', text: `${asked} ${t('explain.rules.overqualified', { value: you })}`, lowered };
  }
  return { state: 'meets', text: `${asked} ${t('explain.rules.youHave', { value: you })}`, lowered };
}

export function educationLine(rule: EducationRuleOut): RuleLine {
  const text = `${t('explain.rules.asks', { what: rule.required_level })} ${t('explain.rules.youHave', { value: rule.candidate_level })}`;
  return { state: rule.fit >= 1 ? 'meets' : 'below', text, lowered: rule.penalty > 0 };
}

// ---------------------------------------------------------------- skills

export interface SkillChip {
  skill: string;
  nice: boolean;
  /** How a matched skill was recognized; null for a missing skill. */
  how: string | null;
  /** True for a skill recognized as close to another of the candidate's skills. */
  close: boolean;
}

export function howFound(s: SkillOut): string | null {
  switch (s.via) {
    case 'list':
      return t('explain.how.list');
    case 'text':
      return t('explain.how.text');
    case 'vector':
      return s.cv_skill ? t('explain.how.closeTo', { skill: s.cv_skill }) : t('explain.how.closeToOne');
    default:
      return null;
  }
}

const chip = (nice: boolean) => (s: SkillOut): SkillChip => ({
  skill: s.skill,
  nice,
  how: howFound(s),
  close: s.via === 'vector',
});

/** Required skills first, then nice-to-have: what the offer insists on comes first. */
export function matchedChips(skills: SkillsOut): SkillChip[] {
  return [...skills.matched.map(chip(false)), ...skills.matched_nice.map(chip(true))];
}

export function missingChips(skills: SkillsOut): SkillChip[] {
  return [...skills.missing.map(chip(false)), ...skills.missing_nice.map(chip(true))];
}

/** "You have 4 of the 7 required skills", or null when the offer lists none. */
export function coverageSentence(skills: SkillsOut): string | null {
  const total = skills.matched.length + skills.missing.length;
  if (total === 0) return null;
  const have = skills.matched.length;
  if (have === total) return t('explain.coverage.all', { count: total });
  return t('explain.coverage.some', { have, count: total });
}

/** "Comptable at Acme" ("Comptable chez Acme"): used by the screen-reader announcements. */
export function offerName(rec: Pick<RecommendationOut, 'title' | 'company'>): string {
  return rec.company ? t('explain.offerAt', { title: rec.title, company: rec.company }) : rec.title;
}
