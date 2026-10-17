import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { vi } from 'vitest';

import { LikedOfferOut, SavedOfferOut } from '../../core/api/models';
import { CandidateSession } from '../../core/candidate-session';
import { Saved, shortDate } from './saved';

const base = (id: number, over: object = {}) => ({
  offer_id: id, title: `Offer ${id}`, company: 'Acme', city: 'Tunis', contract_type: 'CDI',
  url: `https://www.keejob.com/offres-emploi/${id}/`, is_active: true, ...over,
});
const saved = (id: number, over: object = {}): SavedOfferOut => ({ ...base(id, over), saved_at: '2026-10-17T10:00:00Z' });
const liked = (id: number, over: object = {}): LikedOfferOut => ({ ...base(id, over), liked_at: '2026-10-16T10:00:00Z' });
const event = (offer_id: number, action: string) => ({ id: 1, candidate_id: 80, offer_id, action, undoes: null, created_at: '' });

describe('Short dates', () => {
  it('drops the year only for the current year', () => {
    const today = new Date(2026, 9, 17);
    expect(shortDate('2026-10-17T10:00:00Z', today)).toBe('17 Oct');
    expect(shortDate('2025-03-02T10:00:00Z', today)).toBe('2 Mar 2025');
  });
});

describe('Saved page', () => {
  let http: HttpTestingController;

  beforeEach(() => {
    vi.useFakeTimers();
    localStorage.clear();
    TestBed.configureTestingModule({
      imports: [Saved],
      providers: [provideRouter([]), provideHttpClient(), provideHttpClientTesting()],
    });
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => {
    http.verify();
    vi.useRealTimers();
  });

  function open(s: SavedOfferOut[], l: LikedOfferOut[]) {
    TestBed.inject(CandidateSession).remember(80);
    const fixture = TestBed.createComponent(Saved);
    fixture.detectChanges();
    http.expectOne('/api/candidates/80/saved').flush(s);
    http.expectOne('/api/candidates/80/liked').flush(l);
    fixture.detectChanges();
    return { fixture, page: fixture.componentInstance as any, el: fixture.nativeElement as HTMLElement };
  }

  it('asks for an upload when this browser has no CV', () => {
    const fixture = TestBed.createComponent(Saved);
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('Upload your CV first');
  });

  it('lists saved and liked offers, an offer both saved and liked only once', () => {
    const { el } = open([saved(1), saved(2)], [liked(2), liked(3)]);
    const [savedList, likedList] = Array.from(el.querySelectorAll('.list'));
    expect(savedList.querySelectorAll('.row').length).toBe(2);
    expect(likedList.querySelectorAll('.row').length).toBe(1);
    expect(likedList.textContent).toContain('Offer 3');
    expect(el.textContent).toContain('Saved 17 Oct');
  });

  it('marks an expired offer and hides its link', () => {
    const { el } = open([saved(1, { is_active: false })], []);
    expect(el.textContent).toContain('No longer published');
    expect(el.querySelector('a.open')).toBeNull();
  });

  it('removes a saved offer with an unsave, and Undo saves it again at the same place', () => {
    const { fixture, page } = open([saved(1), saved(2), saved(3)], []);
    page.remove(page.saved()[1]);
    expect(page.saved().map((o: any) => o.offer_id)).toEqual([1, 3]);
    const unsave = http.expectOne('/api/candidates/80/feedback');
    expect(unsave.request.body).toEqual({ offer_id: 2, action: 'unsave' });
    unsave.flush(event(2, 'unsave'));
    fixture.detectChanges();
    const undo = Array.from(document.querySelectorAll<HTMLButtonElement>('.mat-mdc-snack-bar-action, button'))
      .find((b) => b.textContent?.trim() === 'Undo');
    undo!.click();
    expect(page.saved().map((o: any) => o.offer_id)).toEqual([1, 2, 3]);
    expect(http.expectOne('/api/candidates/80/feedback').request.body).toEqual({ offer_id: 2, action: 'save' });
  });

  it('puts the offer back when the unsave fails', () => {
    const { page } = open([saved(1)], []);
    page.remove(page.saved()[0]);
    http.expectOne('/api/candidates/80/feedback').flush('down', { status: 503, statusText: 'Down' });
    expect(page.saved().length).toBe(1);
  });

  it('logs an open when the candidate follows the link', () => {
    const { el } = open([], [liked(3)]);
    const link = el.querySelector<HTMLAnchorElement>('a.open')!;
    expect(link.target).toBe('_blank');
    link.addEventListener('click', (e) => e.preventDefault());   // jsdom does not navigate
    link.click();
    expect(http.expectOne('/api/candidates/80/feedback').request.body).toEqual({ offer_id: 3, action: 'open' });
  });
});
