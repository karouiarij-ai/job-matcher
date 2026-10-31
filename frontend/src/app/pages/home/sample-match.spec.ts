import { sampleMatch } from './sample-match';

describe('home example card', () => {
  const rec = sampleMatch(new Date('2026-10-31'));

  it('uses the weights of the candidate interface (skills 0.5, description 0.3, title 0.2)', () => {
    const weights = Object.fromEntries(rec.breakdown!.map((b) => [b.field, b.weight]));
    expect(weights).toEqual({ skills: 0.5, description: 0.3, title: 0.2 });
  });

  it('adds up: each contribution is weight × similarity, and they sum to the score', () => {
    for (const b of rec.breakdown!) expect(b.contribution).toBeCloseTo(b.weight * b.similarity, 6);
    expect(rec.breakdown!.reduce((s, b) => s + b.contribution, 0)).toBeCloseTo(rec.score, 6);
  });
});
