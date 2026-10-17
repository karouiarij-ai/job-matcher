import { RecommendationOut, SkillsOut } from '../../core/api/models';
import {
  baseOf,
  breakdownRows,
  coverageSentence,
  educationLine,
  experienceLine,
  matchedChips,
  missingChips,
  penaltyPoints,
  points,
  rangeText,
  ringSegments,
} from './match-explain';

/**
 * A late-fusion offer with the hand-set weights (0.5, 0.3, 0.2) and one
 * education penalty of 0.075, the case of the accountant's API check:
 * base = 0.35 + 0.225 + 0.14 = 0.715, score = 0.715 * (1 - 0.075).
 */
function lateOffer(over: Partial<RecommendationOut> = {}): RecommendationOut {
  return {
    offer_id: 7, title: 'Comptable', company: 'Acme', city: 'Tunis', contract_type: 'CDI',
    language: 'fr', url: 'https://www.keejob.com/offres-emploi/7/', score: 0.715 * 0.925, base_score: 0.715,
    breakdown: [
      { field: 'skills', similarity: 0.7, weight: 0.5, contribution: 0.35 },
      { field: 'description', similarity: 0.75, weight: 0.3, contribution: 0.225 },
      { field: 'title', similarity: 0.7, weight: 0.2, contribution: 0.14 },
    ],
    skills: null, requirements: null, ...over,
  };
}

const sum = (xs: number[]) => xs.reduce((a, b) => a + b, 0);

describe('Score ring', () => {
  it('draws the field arcs up to the final score and the penalty up to the base', () => {
    const rec = lateOffer();
    const segs = ringSegments(rec);
    expect(segs.map((s) => s.kind)).toEqual(['skills', 'description', 'title', 'penalty']);
    const fieldArcs = segs.filter((s) => s.kind !== 'penalty');
    expect(sum(fieldArcs.map((s) => s.to - s.from))).toBeCloseTo(rec.score, 6);
    expect(segs.at(-1)!.to).toBeCloseTo(0.715, 6);
  });

  it('keeps each field in proportion to its contribution', () => {
    const [skills, description] = ringSegments(lateOffer());
    expect((skills.to - skills.from) / (description.to - description.from)).toBeCloseTo(0.35 / 0.225, 6);
  });

  it('has no penalty arc when no rule lowered the score', () => {
    const segs = ringSegments(lateOffer({ score: 0.715 }));
    expect(segs.some((s) => s.kind === 'penalty')).toBe(false);
  });

  it('is a single arc for early fusion, which has no breakdown', () => {
    expect(ringSegments(lateOffer({ breakdown: null, base_score: null, score: 0.81 }))).toEqual([
      { kind: 'overall', from: 0, to: 0.81 },
    ]);
  });

  it('skips a field whose weight was redistributed (contribution 0)', () => {
    const rec = lateOffer({
      breakdown: [
        { field: 'skills', similarity: 0, weight: 0, contribution: 0 },
        { field: 'description', similarity: 0.7, weight: 0.6, contribution: 0.42 },
        { field: 'title', similarity: 0.6, weight: 0.4, contribution: 0.24 },
      ],
      base_score: 0.66, score: 0.66,
    });
    expect(ringSegments(rec).map((s) => s.kind)).toEqual(['description', 'title']);
  });

  it('never draws below 0 or past the full circle', () => {
    const segs = ringSegments(lateOffer({ breakdown: null, base_score: null, score: -0.2 }));
    expect(segs).toEqual([]);
    expect(points(1.3)).toBe(100);
  });
});

describe('Score breakdown', () => {
  it('adds up on the card: points before, minus points removed, equals the score shown', () => {
    const rec = lateOffer();
    expect(points(baseOf(rec))).toBe(72);
    expect(penaltyPoints(rec)).toBe(6);
    expect(points(rec.score)).toBe(72 - 6);
  });

  it('falls back to the sum of contributions when base_score is missing', () => {
    expect(baseOf(lateOffer({ base_score: null }))).toBeCloseTo(0.715, 6);
  });

  it('lists the fields with their weight and similarity out of 100', () => {
    const rows = breakdownRows(lateOffer(), 'coverage');
    expect(rows.map((r) => [r.label, r.weightPct, r.value])).toEqual([
      ['Skills', 50, 70],
      ['Experience', 30, 75],
      ['Job title', 20, 70],
    ]);
    expect(rows[0].hint).toContain("offer's skills you have");
  });
});

describe('Requirement lines', () => {
  const exp = (candidate_years: number, min_years: number, max_years: number | null, penalty = 0) =>
    experienceLine({ candidate_years, min_years, max_years, fit: 1, penalty });

  it('describes the range as the offer states it', () => {
    expect(rangeText(2, null)).toBe('at least 2 years');
    expect(rangeText(1, null)).toBe('at least 1 year');
    expect(rangeText(0, 2)).toBe('up to 2 years');
    expect(rangeText(3, 3)).toBe('3 years');
    expect(rangeText(3, 5)).toBe('3 to 5 years');
  });

  it('meets, falls short of, or exceeds the range', () => {
    expect(exp(3.7, 3, 5)).toEqual({ state: 'meets', text: 'Asks for 3 to 5 years. You have 3.7.', lowered: false });
    expect(exp(1.5, 5, null, 0.06)).toEqual({ state: 'below', text: 'Asks for at least 5 years. You have 1.5.', lowered: true });
    expect(exp(8, 0, 2, 0.03).text).toBe('Asks for up to 2 years. With 8, you may be overqualified.');
    expect(exp(8, 0, 2).state).toBe('above');
  });

  it('compares degree levels', () => {
    expect(educationLine({ candidate_level: 'Bac+5', required_level: 'Bac+3', fit: 1, penalty: 0 })).toEqual({
      state: 'meets', text: 'Asks for Bac+3. You have Bac+5.', lowered: false,
    });
    expect(educationLine({ candidate_level: 'Bac+3', required_level: 'Bac+5', fit: 0.5, penalty: 0.05 })).toEqual({
      state: 'below', text: 'Asks for Bac+5. You have Bac+3.', lowered: true,
    });
  });
});

describe('Skill chips', () => {
  const skills: SkillsOut = {
    coverage: 0.6,
    matched: [
      { skill: 'Sage', via: 'list', cv_skill: 'Sage' },
      { skill: 'Fiscalité', via: 'vector', cv_skill: 'Déclarations fiscales' },
    ],
    missing: [{ skill: 'IFRS', via: null, cv_skill: null }],
    matched_nice: [{ skill: 'Excel', via: 'text', cv_skill: null }],
    missing_nice: [{ skill: 'SAP', via: null, cv_skill: null }],
  };

  it('puts required skills before nice-to-have ones', () => {
    expect(matchedChips(skills).map((c) => [c.skill, c.nice])).toEqual([['Sage', false], ['Fiscalité', false], ['Excel', true]]);
    expect(missingChips(skills).map((c) => [c.skill, c.nice])).toEqual([['IFRS', false], ['SAP', true]]);
  });

  it('says how each skill was recognized', () => {
    const [sage, fisc, excel] = matchedChips(skills);
    expect(sage.how).toBe('In your skills');
    expect(fisc).toMatchObject({ close: true, how: 'Close to your skill “Déclarations fiscales”' });
    expect(excel.how).toBe('Found in your CV');
    expect(missingChips(skills)[0].how).toBeNull();
  });

  it('counts the required skills only', () => {
    expect(coverageSentence(skills)).toBe('You have 2 of the 3 required skills');
    expect(coverageSentence({ ...skills, missing: [] })).toBe('You have both required skills');
    expect(coverageSentence({ ...skills, matched: [...skills.matched, skills.matched[0]], missing: [] })).toBe(
      'You have all 3 required skills',
    );
    expect(coverageSentence({ ...skills, matched: [], missing: [] })).toBeNull();
  });
});
