import { convertToParamMap } from '@angular/router';

import {
  NO_FILTERS,
  activeCount,
  chipsOf,
  clampScore,
  fromParams,
  sameFilters,
  toDeckQuery,
  toQueryParams,
  withoutChip,
} from './deck-filters';

describe('Deck filters', () => {
  it('reads cities, contracts and the minimum score from the address', () => {
    const f = fromParams(convertToParamMap({ city: ['Tunis', 'Ariana'], contract: 'CDI', min: '50' }));
    expect(f).toEqual({ cities: ['Tunis', 'Ariana'], contracts: ['CDI'], minScore: 50 });
  });

  it('drops blanks and duplicates that differ only by case, as the API compares cities', () => {
    const f = fromParams(convertToParamMap({ city: ['Tunis', ' tunis ', '', 'Sfax'] }));
    expect(f.cities).toEqual(['Tunis', 'Sfax']);
  });

  it('turns a broken or out-of-range minimum into a slider value', () => {
    expect(clampScore(Number('abc'))).toBe(0);
    expect(clampScore(-10)).toBe(0);
    expect(clampScore(52)).toBe(50);
    expect(clampScore(53)).toBe(55);
    expect(clampScore(99)).toBe(90);
  });

  it('writes the address with nulls for empty filters, so the keys disappear', () => {
    expect(toQueryParams(NO_FILTERS)).toEqual({ city: null, contract: null, min: null });
    expect(toQueryParams({ cities: ['Tunis'], contracts: [], minScore: 40 })).toEqual({ city: ['Tunis'], contract: null, min: 40 });
  });

  it('sends the minimum to the API as a fraction of the card score', () => {
    expect(toDeckQuery({ cities: ['Tunis'], contracts: ['CDI'], minScore: 55 }))
      .toEqual({ city: ['Tunis'], contract: ['CDI'], min_score: 0.55 });
    expect(toDeckQuery(NO_FILTERS).min_score).toBeNull();
  });

  it('counts one filter per city, per contract and for the minimum', () => {
    expect(activeCount(NO_FILTERS)).toBe(0);
    expect(activeCount({ cities: ['Tunis', 'Sfax'], contracts: ['CDI'], minScore: 30 })).toBe(4);
  });

  it('compares filters as sets, ignoring order and case', () => {
    const a = { cities: ['Tunis', 'Sfax'], contracts: ['CDI'], minScore: 0 };
    expect(sameFilters(a, { cities: ['sfax', 'TUNIS'], contracts: ['CDI'], minScore: 0 })).toBe(true);
    expect(sameFilters(a, { ...a, minScore: 5 })).toBe(false);
    expect(sameFilters(a, { ...a, contracts: ['CDD'] })).toBe(false);
  });

  it('shows one removable chip per filter, and removing one keeps the others', () => {
    const f = { cities: ['Tunis'], contracts: ['CDI'], minScore: 50 };
    const chips = chipsOf(f);
    expect(chips.map((c) => c.label)).toEqual(['Tunis', 'CDI', 'Score ≥ 50']);
    expect(withoutChip(f, chips[0])).toEqual({ cities: [], contracts: ['CDI'], minScore: 50 });
    expect(withoutChip(f, chips[2])).toEqual({ cities: ['Tunis'], contracts: ['CDI'], minScore: 0 });
  });
});
