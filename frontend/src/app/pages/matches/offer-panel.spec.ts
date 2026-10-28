import { TestBed } from '@angular/core/testing';
import { MAT_DIALOG_DATA, MatDialogRef } from '@angular/material/dialog';
import { vi } from 'vitest';

import { OfferDetailsOut, RecommendationOut } from '../../core/api/models';
import { OfferPanel, withDate } from './offer-panel';

function rec(details: Partial<OfferDetailsOut> | null = {}): RecommendationOut {
  return {
    offer_id: 7, title: 'Comptable', company: 'Acme', city: 'Tunis', contract_type: 'CDI', language: 'fr',
    url: 'https://www.keejob.com/offres-emploi/7/', score: 0.62, base_score: 0.62, breakdown: null,
    skills: null, requirements: null,
    details: details && {
      sector: 'Banque / Finance', work_mode: 'Hybride', salary: null,
      published_at: '2026-10-24', closes_at: '2026-10-30',
      languages: [{ code: 'fr', candidate_reads: true, blocking: false },
                  { code: 'en', candidate_reads: false, blocking: false }],
      description: 'Missions :\n- Tenir la comptabilité\n- Déclarations\n\nProfil : Bac+3',
      ...details,
    },
  };
}

describe('Offer panel', () => {
  let close: ReturnType<typeof vi.fn>;
  let onOpen: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date(2026, 9, 26, 10, 0));
  });
  afterEach(() => vi.useRealTimers());

  function open(r: RecommendationOut, section?: 'why' | 'offer') {
    close = vi.fn();
    onOpen = vi.fn();
    TestBed.configureTestingModule({
      imports: [OfferPanel],
      providers: [
        { provide: MAT_DIALOG_DATA, useValue: { rec: r, rank: 3, onOpen, section } },
        { provide: MatDialogRef, useValue: { close } },
      ],
    });
    const fixture = TestBed.createComponent(OfferPanel);
    fixture.detectChanges();
    return fixture.nativeElement as HTMLElement;
  }

  const facts = (el: HTMLElement) =>
    [...el.querySelectorAll('.fact')].map((f) => {
      const dt = f.querySelector('dt')!;
      const icon = dt.querySelector('mat-icon')!.textContent!;
      return [dt.textContent!.replace(icon, '').trim(), f.querySelector('dd')!.textContent!.trim()];
    });

  it('lists every fact, translated, with the salary marked as not disclosed', () => {
    const el = open(rec());
    expect(el.textContent).toContain('#3 for you · match 62 / 100');
    expect(facts(el)).toEqual([
      ['Sector', 'Banque / Finance'],
      ['City', 'Tunis'],
      ['Contract', 'CDI'],
      ['Work mode', 'Hybrid'],
      ['Salary', 'Not disclosed'],
      ['Posted', '2 days ago · 24 Oct'],
      ['Closes', 'In 4 days · 30 Oct'],
      ['Written in', 'French'],
    ]);
    expect(el.querySelector('.fact--missing dd')!.textContent).toContain('Not disclosed');
    expect(el.querySelector('.fact--flag dd')!.textContent).toContain('In 4 days');
  });

  it('shows the languages against the CV, with a hint for the missing ones', () => {
    const el = open(rec());
    const langs = [...el.querySelectorAll('.lang')].map((l) =>
      [l.querySelector('.lang__name')!.textContent, l.querySelector('.lang__note')!.textContent, l.classList.contains('lang--reads')]);
    expect(langs).toEqual([['French', 'In your CV', true], ['English', 'Not in your CV', false]]);
    expect(el.textContent).toContain('add them to your profile');
  });

  it('keeps the paragraphs and line breaks of the description', () => {
    const el = open(rec());
    const ps = el.querySelectorAll('.desc p');
    expect(ps.length).toBe(2);
    expect(ps[0].textContent).toBe('Missions :\n- Tenir la comptabilité\n- Déclarations');
  });

  it('says so when the offer has no description or details', () => {
    const el = open(rec(null));
    expect(el.textContent).toContain('The offer has no description.');
    expect(el.querySelector('.langs')).toBeNull();
  });

  it('records the open and closes with the chosen reaction', () => {
    const el = open(rec());
    (el.querySelector('a.view') as HTMLAnchorElement).dispatchEvent(new MouseEvent('click', { cancelable: true }));
    expect(onOpen).toHaveBeenCalledTimes(1);
    (el.querySelector('.act--like') as HTMLButtonElement).click();
    expect(close).toHaveBeenCalledWith('like');
  });

  it('words the dates without repeating the row label', () => {
    const today = new Date(2026, 9, 26);
    expect(withDate('Posted today', '2026-10-26', today)).toBe('Today · 26 Oct');
    expect(withDate('Closes tomorrow', '2026-10-27', today)).toBe('Tomorrow · 27 Oct');
    expect(withDate('Closes 3 Nov', '2026-11-03', today)).toBe('3 Nov');
  });

  it('starts with why the offer matches, then the offer', () => {
    const el = open(rec());
    const parts = [...el.querySelectorAll('.part__title')].map((h) => h.textContent!.trim());
    expect(parts).toEqual(['Why this match', 'The offer']);
    expect(el.querySelector('.part--why km-match-why')).not.toBeNull();
  });

  it('opens at the offer from "More details"', () => {
    const el = open(rec(), 'offer');
    // jsdom has no layout: the panel asked to scroll, without throwing.
    expect(el.querySelector('#o-offer')).not.toBeNull();
  });
});
