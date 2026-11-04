import { Fusion, LabEvaluationOut, RankConfigOut, SkillsMode } from '../../core/api/models';
import { t } from '../../core/i18n/language';

/**
 * What the comparison page computes from two lab rankings: pure functions,
 * kept apart from the components so they can be tested on their own.
 *
 * Vocabulary: "A" is the left ranking, "B" the right one. A rank move is
 * read from A to B: an offer at rank 5 in A and rank 2 in B moved up 3.
 */

export type LabConfig = RankConfigOut;

/** Ground-truth grades of the annotation guide (translation keys). */
export const LABEL_TEXT: Record<number, string> = {
  0: 'lab.grades.0',
  1: 'lab.grades.1',
  2: 'lab.grades.2',
  3: 'lab.grades.3',
};

export interface Preset {
  id: string;
  /** Translation key. */
  label: string;
  /** What the comparison isolates, shown as the preset's tooltip (translation key). */
  question: string;
  a: LabConfig;
  b: LabConfig;
}

/**
 * The configuration chosen in the first evaluation (v1.0): late fusion,
 * cosine of the skill lists, rules on, multilingual MiniLM. The design-choice
 * presets compare it with one change, as in the modeling chapter.
 */
const LATE: LabConfig = { model: 'main', fusion: 'late', skills: 'cosine', rules: true };

/**
 * The configuration of the candidate interface since v1.1 (backend
 * app/config.py): the same late fusion plus TF-IDF on normalized scores.
 */
export const HYBRID: LabConfig = { model: 'main', fusion: 'hybrid', skills: 'cosine', rules: true };

/**
 * One-click comparisons, one per design choice of the modeling chapter.
 * Each changes a single setting between A and B, so a difference in the
 * rankings can only come from that setting.
 */
export const PRESETS: Preset[] = [
  {
    id: 'version',
    label: 'lab.presets.version.label',
    question: 'lab.presets.version.question',
    a: LATE,
    b: HYBRID,
  },
  {
    id: 'fusion',
    label: 'lab.presets.fusion.label',
    question: 'lab.presets.fusion.question',
    a: { ...LATE, fusion: 'early' },
    b: LATE,
  },
  {
    id: 'model',
    label: 'lab.presets.model.label',
    question: 'lab.presets.model.question',
    a: { ...LATE, model: 'baseline' },
    b: LATE,
  },
  {
    id: 'skills',
    label: 'lab.presets.skills.label',
    question: 'lab.presets.skills.question',
    a: { ...LATE, skills: 'coverage' },
    b: LATE,
  },
  {
    id: 'rules',
    label: 'lab.presets.rules.label',
    question: 'lab.presets.rules.question',
    a: { ...LATE, rules: false },
    b: LATE,
  },
];

/**
 * Settings that change the ranking: skills and rules only exist in late
 * fusion, and the hybrid is one fixed configuration (cosine skills, rules on).
 */
export function effective(c: LabConfig): LabConfig {
  if (c.fusion === 'early') return { model: c.model, fusion: 'early', skills: 'coverage', rules: true };
  if (c.fusion === 'hybrid') return { model: c.model, fusion: 'hybrid', skills: 'cosine', rules: true };
  return c;
}

export function sameConfig(a: LabConfig, b: LabConfig): boolean {
  const x = effective(a);
  const y = effective(b);
  return (
    x.model === y.model && x.fusion === y.fusion && x.skills === y.skills && x.rules === y.rules
  );
}

/** The preset two configurations form, if any. */
export function presetOf(a: LabConfig, b: LabConfig): Preset | undefined {
  return PRESETS.find((p) => sameConfig(p.a, a) && sameConfig(p.b, b));
}

/** A configuration in plain words, without the model: "Late fusion, skill coverage, rules on". */
export function describe(c: LabConfig): string {
  if (c.fusion === 'early') return t('lab.config.early');
  if (c.fusion === 'hybrid') return t('lab.config.hybridDescribe');
  return t('lab.config.describe', {
    skills: t(c.skills === 'coverage' ? 'lab.config.coverageLower' : 'lab.config.cosineLower'),
    rules: t(c.rules ? 'lab.config.rulesOn' : 'lab.config.rulesOff'),
  });
}

// ---------------------------------------------------------------- the page address

/**
 * A configuration as one query-parameter value, "main.late.cosine.1", so a
 * comparison can be bookmarked or reloaded during the defense.
 */
export function encodeConfig(c: LabConfig): string {
  return [c.model, c.fusion, c.skills, c.rules ? 1 : 0].join('.');
}

export function decodeConfig(
  value: string | null,
  models: string[],
  fallback: LabConfig,
): LabConfig {
  const [model, fusion, skills, rules] = (value ?? '').split('.');
  if (
    !models.includes(model) ||
    !isFusion(fusion) ||
    !isSkills(skills) ||
    !['0', '1'].includes(rules)
  ) {
    return fallback;
  }
  return { model, fusion, skills, rules: rules === '1' };
}

const isFusion = (v: string): v is Fusion => v === 'early' || v === 'late' || v === 'hybrid';
const isSkills = (v: string): v is SkillsMode => v === 'cosine' || v === 'coverage';

// ---------------------------------------------------------------- rank moves

/** Where an offer of one ranking sits in the other. */
export interface Move {
  /** 1-based rank in the other ranking; null when the other ranking does not show it. */
  otherRank: number | null;
  /** Ranks gained compared with the other ranking (positive: higher here); null when absent there. */
  delta: number | null;
}

/** For each offer of `here`, its rank in `other` and how far it moved. */
export function moves(here: number[], other: number[]): Map<number, Move> {
  const at = new Map(other.map((id, i) => [id, i + 1]));
  return new Map(
    here.map((id, i) => {
      const otherRank = at.get(id) ?? null;
      return [id, { otherRank, delta: otherRank === null ? null : otherRank - (i + 1) }];
    }),
  );
}

/** Offers both rankings show. */
export function shared(a: number[], b: number[]): number {
  const inB = new Set(b);
  return new Set(a.filter((id) => inB.has(id))).size;
}

// ---------------------------------------------------------------- metrics

export interface MetricRow {
  key: string;
  label: string;
  /** What the metric answers, for its tooltip. */
  help: string;
  a: number | null;
  b: number | null;
  /** b - a, when both exist. */
  delta: number | null;
}

/** The metrics of the main results table, in its order; label and help are translation keys. */
const METRICS: Omit<MetricRow, 'a' | 'b' | 'delta'>[] = [
  { key: 'NDCG@10', label: 'lab.metrics.ndcg.label', help: 'lab.metrics.ndcg.help' },
  { key: 'P@10', label: 'lab.metrics.p.label', help: 'lab.metrics.p.help' },
  { key: 'R@10', label: 'lab.metrics.r.label', help: 'lab.metrics.r.help' },
  { key: 'MRR@10', label: 'lab.metrics.mrr.label', help: 'lab.metrics.mrr.help' },
  { key: 'judged@10', label: 'lab.metrics.judged.label', help: 'lab.metrics.judged.help' },
];

export function metricRows(a: LabEvaluationOut | null, b: LabEvaluationOut | null): MetricRow[] {
  const ma = a?.metrics ?? null;
  const mb = b?.metrics ?? null;
  if (!ma && !mb) return [];
  return METRICS.filter((m) => (ma && m.key in ma) || (mb && m.key in mb)).map((m) => {
    const va = ma?.[m.key] ?? null;
    const vb = mb?.[m.key] ?? null;
    return { ...m, label: t(m.label), help: t(m.help), a: va, b: vb, delta: va !== null && vb !== null ? vb - va : null };
  });
}

/** A metric on the page: two decimals; the judged share as a percentage. */
export function formatMetric(key: string, value: number | null): string {
  if (value === null) return '–';
  return key.startsWith('judged') ? `${Math.round(value * 100)} %` : value.toFixed(2);
}

/** A difference: signed, and blank under half a hundredth. */
export function formatDelta(key: string, delta: number | null): string {
  if (delta === null) return '';
  if (key.startsWith('judged')) {
    const pts = Math.round(delta * 100);
    return pts === 0 ? '' : `${pts > 0 ? '+' : '−'}${Math.abs(pts)}`;
  }
  if (Math.abs(delta) < 0.005) return '';
  return `${delta > 0 ? '+' : '−'}${Math.abs(delta).toFixed(2)}`;
}
