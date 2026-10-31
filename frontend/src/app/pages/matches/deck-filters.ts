import { ParamMap, Params } from '@angular/router';

import { DeckQuery } from '../../core/api/models';
import { t } from '../../core/i18n/language';

/**
 * The candidate's filters on the deck (UX requirements: location, contract
 * type, minimum match score).
 *
 * Cities and contract types are hard filters: an offer outside them is never
 * shown, however close its text is. The minimum score is the threshold of the
 * specification: cosine-based scores never run out, so it hides offers too
 * weak to be worth a card.
 *
 * The minimum is kept in points out of 100, the scale of the score ring on
 * every card, so "at least 50" in the filters means "50 or more" on the
 * cards. The API takes it as a fraction (min_score = points / 100) and
 * applies it to the final score, after the requirement penalties: the same
 * number the card shows.
 */
export interface DeckFilters {
  cities: string[];
  contracts: string[];
  /** Minimum score in points out of 100; 0 means any score. */
  minScore: number;
}

export const NO_FILTERS: DeckFilters = { cities: [], contracts: [], minScore: 0 };

/** Slider range: above 90 no offer would remain, so the slider stops there. */
export const MIN_SCORE_MAX = 90;
export const MIN_SCORE_STEP = 5;

/**
 * Filters live in the page address (/matches?city=Tunis&contract=CDI&min=50):
 * a reload or a bookmark keeps them, and the address shows what the deck is
 * filtered on. Lists are repeated keys, like the API's.
 */
const KEYS = { city: 'city', contract: 'contract', min: 'min' } as const;

/** Read the filters from the address, ignoring values the deck cannot use. */
export function fromParams(params: ParamMap): DeckFilters {
  return {
    cities: unique(params.getAll(KEYS.city)),
    contracts: unique(params.getAll(KEYS.contract)),
    minScore: clampScore(Number(params.get(KEYS.min))),
  };
}

/** Query parameters for router.navigate: null removes a key from the address. */
export function toQueryParams(f: DeckFilters): Params {
  return {
    [KEYS.city]: f.cities.length ? f.cities : null,
    [KEYS.contract]: f.contracts.length ? f.contracts : null,
    [KEYS.min]: f.minScore > 0 ? f.minScore : null,
  };
}

/** The filters as the recommendations endpoint expects them. */
export function toDeckQuery(f: DeckFilters): Pick<DeckQuery, 'city' | 'contract' | 'min_score'> {
  return { city: f.cities, contract: f.contracts, min_score: f.minScore > 0 ? f.minScore / 100 : null };
}

export function activeCount(f: DeckFilters): number {
  return f.cities.length + f.contracts.length + (f.minScore > 0 ? 1 : 0);
}

export function sameFilters(a: DeckFilters, b: DeckFilters): boolean {
  return a.minScore === b.minScore && sameSet(a.cities, b.cities) && sameSet(a.contracts, b.contracts);
}

/** One removable chip of the filter bar. */
export interface FilterChip {
  kind: 'city' | 'contract' | 'min';
  value: string;
  label: string;
}

export function chipsOf(f: DeckFilters): FilterChip[] {
  return [
    ...f.cities.map((c) => ({ kind: 'city' as const, value: c, label: c })),
    ...f.contracts.map((c) => ({ kind: 'contract' as const, value: c, label: c })),
    ...(f.minScore > 0 ? [{ kind: 'min' as const, value: String(f.minScore), label: t('filters.chipMin', { value: f.minScore }) }] : []),
  ];
}

export function withoutChip(f: DeckFilters, chip: FilterChip): DeckFilters {
  switch (chip.kind) {
    case 'city':
      return { ...f, cities: f.cities.filter((c) => c !== chip.value) };
    case 'contract':
      return { ...f, contracts: f.contracts.filter((c) => c !== chip.value) };
    case 'min':
      return { ...f, minScore: 0 };
  }
}

/** A whole multiple of the slider step between 0 and the maximum; anything else is "any score". */
export function clampScore(value: number): number {
  if (!Number.isFinite(value) || value <= 0) return 0;
  const stepped = Math.round(value / MIN_SCORE_STEP) * MIN_SCORE_STEP;
  return Math.min(MIN_SCORE_MAX, stepped);
}

/**
 * Trimmed, non-empty, without case-insensitive duplicates. Cities are
 * compared ignoring case by the API too (lower(city)), so "tunis" and
 * "Tunis" are one filter.
 */
function unique(values: string[]): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const raw of values) {
    const value = raw.trim();
    const key = value.toLowerCase();
    if (!value || seen.has(key)) continue;
    seen.add(key);
    out.push(value);
  }
  return out;
}

function sameSet(a: string[], b: string[]): boolean {
  if (a.length !== b.length) return false;
  const lower = new Set(a.map((v) => v.toLowerCase()));
  return b.every((v) => lower.has(v.toLowerCase()));
}
