import { LabEvaluationOut } from '../../core/api/models';
import {
  HYBRID,
  PRESETS,
  decodeConfig,
  describe as describeConfig,
  encodeConfig,
  formatDelta,
  formatMetric,
  metricRows,
  moves,
  presetOf,
  sameConfig,
  shared,
} from './lab-compare';

const LATE = { model: 'main', fusion: 'late', skills: 'cosine', rules: true } as const;

function ev(metrics: Record<string, number> | null): LabEvaluationOut {
  return {
    cv_key: 'cv_a',
    frozen_at: null,
    catalog: 'frozen',
    comparable: true,
    relevant_from: 2,
    judged_offers: 10,
    relevant_offers: 3,
    metrics,
  };
}

describe('lab configurations', () => {
  it('ignores skill scoring and rules in early fusion', () => {
    expect(
      sameConfig(
        { ...LATE, fusion: 'early', rules: false },
        { ...LATE, fusion: 'early', skills: 'coverage' },
      ),
    ).toBe(true);
    expect(sameConfig(LATE, { ...LATE, rules: false })).toBe(false);
  });

  it('changes exactly one setting in every preset', () => {
    for (const p of PRESETS) {
      const changed = (['model', 'fusion', 'skills', 'rules'] as const).filter(
        (k) => p.a[k] !== p.b[k],
      );
      expect(changed.length, p.id).toBe(1);
    }
  });

  it('recognises a preset whatever the irrelevant settings', () => {
    expect(presetOf({ ...LATE, fusion: 'early', skills: 'coverage' }, LATE)?.id).toBe('fusion');
    expect(presetOf(LATE, LATE)).toBeUndefined();
  });

  it('compares the design choices against v1.0, and v1.0 against v1.1 first', () => {
    expect(PRESETS[0].id).toBe('version');
    expect([PRESETS[0].a, PRESETS[0].b]).toEqual([LATE, HYBRID]);
    for (const p of PRESETS.slice(1)) expect(p.b, p.id).toEqual(LATE);
  });

  it('treats the hybrid as one fixed configuration', () => {
    expect(sameConfig(HYBRID, { ...HYBRID, skills: 'coverage', rules: false })).toBe(true);
    expect(sameConfig(HYBRID, LATE)).toBe(false);
    expect(decodeConfig(encodeConfig(HYBRID), ['main'], LATE)).toEqual(HYBRID);
    expect(describeConfig(HYBRID)).toContain('TF-IDF');
  });

  it('round-trips through the page address and rejects bad values', () => {
    const c = { ...LATE, model: 'baseline', rules: false };
    expect(decodeConfig(encodeConfig(c), ['main', 'baseline'], LATE)).toEqual(c);
    expect(decodeConfig('mpnet.late.coverage.1', ['main'], LATE)).toEqual(LATE); // not embedded
    expect(decodeConfig('main.mid.coverage.1', ['main'], LATE)).toEqual(LATE);
    expect(decodeConfig(null, ['main'], LATE)).toEqual(LATE);
  });

  it('describes a configuration in plain words', () => {
    expect(describeConfig({ ...LATE, fusion: 'early' })).toBe('Early fusion');
    expect(describeConfig({ ...LATE, skills: 'cosine', rules: false })).toBe(
      'Late fusion, cosine of skills, rules off',
    );
  });
});

describe('rank moves', () => {
  it('reads moves from the other ranking to this one', () => {
    const m = moves([7, 3, 9], [3, 5, 7]);
    expect(m.get(7)).toEqual({ otherRank: 3, delta: 2 }); // rank 3 there, rank 1 here: up 2
    expect(m.get(3)).toEqual({ otherRank: 1, delta: -1 });
    expect(m.get(9)).toEqual({ otherRank: null, delta: null });
  });

  it('counts the offers both rankings show', () => {
    expect(shared([1, 2, 3, 4], [4, 9, 2])).toBe(2);
    expect(shared([], [1])).toBe(0);
  });
});

describe('metrics', () => {
  it('lines up both sides with the difference B - A', () => {
    const rows = metricRows(
      ev({ 'NDCG@10': 0.5, 'P@10': 0.3, 'judged@10': 1 }),
      ev({ 'NDCG@10': 0.62, 'P@10': 0.3 }),
    );
    expect(rows.map((r) => r.key)).toEqual(['NDCG@10', 'P@10', 'judged@10']);
    expect(rows[0].delta).toBeCloseTo(0.12);
    expect(rows[2]).toMatchObject({ a: 1, b: null, delta: null });
  });

  it('has no rows without metrics', () => {
    expect(metricRows(null, ev(null))).toEqual([]);
  });

  it('formats values and differences', () => {
    expect(formatMetric('P@10', 0.3)).toBe('0.30');
    expect(formatMetric('judged@10', 0.9)).toBe('90 %');
    expect(formatMetric('P@10', null)).toBe('–');
    expect(formatDelta('NDCG@10', 0.123)).toBe('+0.12');
    expect(formatDelta('NDCG@10', -0.05)).toBe('−0.05');
    expect(formatDelta('NDCG@10', 0.001)).toBe('');
    expect(formatDelta('judged@10', -0.1)).toBe('−10');
  });
});
