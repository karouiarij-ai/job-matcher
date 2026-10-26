import { OfferDetailsOut } from '../../core/api/models';
import {
  closingLine,
  daysUntil,
  glanceChips,
  languageName,
  paragraphs,
  postedLine,
  salaryLabel,
  shortDate,
  unreadLanguages,
  workModeLabel,
} from './offer-facts';

/** Monday 26 October 2026, local time. */
const TODAY = new Date(2026, 9, 26, 15, 30);

function details(over: Partial<OfferDetailsOut> = {}): OfferDetailsOut {
  return { sector: null, work_mode: null, salary: null, published_at: null, closes_at: null,
           languages: [], description: null, ...over };
}

describe('Offer facts', () => {
  it('translates the usual work modes and keeps anything else as published', () => {
    expect(workModeLabel('Sur site')).toBe('On site');
    expect(workModeLabel('Hybride')).toBe('Hybrid');
    expect(workModeLabel('À distance')).toBe('Remote');
    expect(workModeLabel('  Télétravail ')).toBe('Remote');
    expect(workModeLabel('Itinérant')).toBe('Itinérant');
    expect(workModeLabel('')).toBeNull();
    expect(workModeLabel(null)).toBeNull();
  });

  it('words Keejob salaries in English and keeps other shapes as published', () => {
    expect(salaryLabel('800 - 1000 TND / Mois')).toBe('800–1,000 TND / month');
    expect(salaryLabel('1800 - 1900 TND / Mois')).toBe('1,800–1,900 TND / month');
    expect(salaryLabel('2 000 - 3 000 TND / mois')).toBe('2,000–3,000 TND / month');
    expect(salaryLabel('24000 TND / An')).toBe('24,000 TND / year');
    expect(salaryLabel('1500 DT')).toBe('1,500 TND');
    expect(salaryLabel('1500')).toBe('1,500 TND');
    expect(salaryLabel('1000 TND / Lune')).toBe('1000 TND / Lune');
    expect(salaryLabel('Entre 1000 et 1200 DT')).toBe('Entre 1000 et 1200 DT');
    expect(salaryLabel('  ')).toBeNull();
  });

  it('counts whole days whatever the time of day', () => {
    expect(daysUntil('2026-10-26', TODAY)).toBe(0);
    expect(daysUntil('2026-10-27', TODAY)).toBe(1);
    expect(daysUntil('2026-10-20', TODAY)).toBe(-6);
    expect(daysUntil('2026-11-02T00:00:00', TODAY)).toBe(7);
  });

  it('writes short dates, with the year only when it differs', () => {
    expect(shortDate('2026-11-12', TODAY)).toBe('12 Nov');
    expect(shortDate('2025-12-03', TODAY)).toBe('3 Dec 2025');
  });

  it('flags a closing date within a week', () => {
    expect(closingLine('2026-10-26', TODAY)).toEqual({ text: 'Closes today', flag: true });
    expect(closingLine('2026-10-27', TODAY)).toEqual({ text: 'Closes tomorrow', flag: true });
    expect(closingLine('2026-11-02', TODAY)).toEqual({ text: 'Closes in 7 days', flag: true });
    expect(closingLine('2026-11-03', TODAY)).toEqual({ text: 'Closes 3 Nov', flag: false });
    expect(closingLine('2026-10-25', TODAY)).toEqual({ text: 'Closing date passed', flag: true });
    expect(closingLine(null, TODAY)).toBeNull();
  });

  it('marks an offer posted in the last three days as new', () => {
    expect(postedLine('2026-10-26', TODAY)).toEqual({ text: 'Posted today', flag: true });
    expect(postedLine('2026-10-25', TODAY)).toEqual({ text: 'Posted yesterday', flag: true });
    expect(postedLine('2026-10-23', TODAY)).toEqual({ text: 'Posted 3 days ago', flag: true });
    expect(postedLine('2026-10-22', TODAY)).toEqual({ text: 'Posted 4 days ago', flag: false });
    expect(postedLine('2026-10-01', TODAY)).toEqual({ text: 'Posted 1 Oct', flag: false });
    expect(postedLine('2026-10-28', TODAY)?.text).toBe('Posted today');
  });

  it('keeps the glance row to the facts that change a decision', () => {
    const chips = glanceChips(details({
      salary: '1800', work_mode: 'Sur site', sector: 'Banque',
      closes_at: '2026-10-29', published_at: '2026-10-25',
      languages: [
        { code: 'fr', candidate_reads: true, blocking: false },
        { code: 'en', candidate_reads: false, blocking: false },
      ],
    }), TODAY);
    expect(chips.map((c) => [c.tone, c.text])).toEqual([
      ['plain', '1,800 TND'],
      ['soon', 'Closes in 3 days'],
      ['new', 'Posted yesterday'],
      ['warn', 'Asks for English'],
    ]);
  });

  it('shows no glance chip for an offer far from closing, posted long ago, without salary', () => {
    expect(glanceChips(details({ closes_at: '2026-12-01', published_at: '2026-09-01' }), TODAY)).toEqual([]);
    expect(glanceChips(null, TODAY)).toEqual([]);
  });

  it('does not flag Arabic on the card', () => {
    const chips = glanceChips(details({ languages: [
      { code: 'ar', candidate_reads: false, blocking: false },
      { code: 'en', candidate_reads: false, blocking: false },
    ] }), TODAY);
    expect(chips.map((c) => c.text)).toEqual(['Asks for English']);
  });

  it('lists the languages the CV does not show', () => {
    const needs = [
      { code: 'ar', candidate_reads: false, blocking: false },
      { code: 'de', candidate_reads: true, blocking: true },
    ];
    expect(unreadLanguages(needs).map((n) => n.code)).toEqual(['ar']);
    expect(unreadLanguages(undefined)).toEqual([]);
    expect(languageName('pt')).toBe('Portuguese');
    expect(languageName('xx')).toBe('XX');
  });

  it('splits the description on blank lines only', () => {
    expect(paragraphs('Missions :\n- Développer\n- Tester\n\nProfil : Bac+5\n \n')).toEqual([
      'Missions :\n- Développer\n- Tester',
      'Profil : Bac+5',
    ]);
    expect(paragraphs(null)).toEqual([]);
  });
});
