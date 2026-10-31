import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';
import { RouterTestingHarness } from '@angular/router/testing';
import { vi } from 'vitest';

import { CandidateDetail, RecommendationOut, RecommendationsOut } from '../../core/api/models';
import { CandidateSession } from '../../core/candidate-session';
import { BATCH, Matches } from './matches';
import { axisOf, decide, lean, threshold } from './swipe';

describe('Swipe rule', () => {
  it('needs 30% of the card width, capped at 140 px', () => {
    expect(threshold(300)).toBe(90);
    expect(threshold(1000)).toBe(140);
  });

  it('decides by distance or by a flick, and springs back otherwise', () => {
    expect(decide(100, 0, 300)).toBe('like');
    expect(decide(-100, 0, 300)).toBe('dismiss');
    expect(decide(60, 0, 300)).toBeNull();
    expect(decide(60, 0.9, 300)).toBe('like');
    expect(decide(-50, -0.8, 300)).toBe('dismiss');
  });

  it('ignores a flick that is too short or against the drag', () => {
    expect(decide(20, 2, 300)).toBeNull();
    expect(decide(60, -0.9, 300)).toBeNull();
  });

  it('grows the stamp with the drag', () => {
    expect(lean(45, 300)).toBeCloseTo(0.5, 6);
    expect(lean(-500, 300)).toBe(1);
  });

  it('lets a mostly vertical gesture scroll the card', () => {
    expect(axisOf(3, 4)).toBeNull();
    expect(axisOf(12, 4)).toBe('x');
    expect(axisOf(9, 9)).toBe('y');
  });
});

function candidate(over: Partial<CandidateDetail> = {}): CandidateDetail {
  return {
    id: 80, cv_key: 'up_x', source: 'upload', status: 'ready', stage: null, error: null,
    title: 'Comptable', language: 'fr', location: 'Tunis', years_of_experience: 4, skills: ['Sage'],
    experiences: [], experience_periods: [], education: [], languages: [], language_codes: ['fr'],
    readable_languages: ['fr'], summary: null, experience_text: null, ...over,
  };
}

function offer(id: number, score = 0.6): RecommendationOut {
  return {
    offer_id: id, title: `Offer ${id}`, company: 'Acme', city: 'Tunis', contract_type: 'CDI', language: 'fr',
    url: null, score, base_score: score,
    breakdown: [{ field: 'skills', similarity: score, weight: 1, contribution: score }],
    skills: { coverage: 0.5, matched: [{ skill: 'Sage', via: 'list', cv_skill: 'Sage' }], missing: [], matched_nice: [], missing_nice: [] },
    requirements: null,
  };
}

function page(items: RecommendationOut[]): RecommendationsOut {
  return {
    candidate_id: 80, model: 'm', fusion: 'late', skills_mode: 'coverage', weights: null, penalties: null,
    k: items.length, filters: { languages: ['fr'], cities: [], contract_types: [], min_score: null }, items,
  };
}

const ids = (from: number, n: number) => Array.from({ length: n }, (_, i) => offer(from + i));

describe('Matches deck', () => {
  let http: HttpTestingController;

  beforeEach(() => {
    vi.useFakeTimers();
    localStorage.clear();
    TestBed.configureTestingModule({
      imports: [Matches],
      providers: [provideRouter([]), provideHttpClient(), provideHttpClientTesting()],
    });
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => {
    http.verify();
    vi.useRealTimers();
  });

  /** Open the deck for candidate 80 and answer the first ranking with `first`. */
  function open(first: RecommendationOut[], k = BATCH) {
    TestBed.inject(CandidateSession).remember(80);
    const fixture = TestBed.createComponent(Matches);
    fixture.detectChanges();
    http.expectOne('/api/candidates/80').flush(candidate());
    http.expectOne(`/api/candidates/80/recommendations?k=${k}`).flush(page(first));
    fixture.detectChanges();
    return { fixture, deck: fixture.componentInstance as any, el: fixture.nativeElement as HTMLElement };
  }

  function swipe(ctx: ReturnType<typeof open>, dir: 'like' | 'dismiss') {
    ctx.deck.swipe(dir);
    vi.advanceTimersByTime(400);
    ctx.fixture.detectChanges();
  }

  it('asks for an upload when this browser has no CV', () => {
    const fixture = TestBed.createComponent(Matches);
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('Upload your CV first');
  });

  it('shows the best offer in front, explained, with two cards behind', () => {
    const { el } = open(ids(1, BATCH));
    const slots = el.querySelectorAll('.slot');
    expect(slots.length).toBe(3);
    expect(slots[0].textContent).toContain('Offer 1');
    expect(slots[0].textContent).toContain('#1 for you');
    expect(slots[0].textContent).toContain('Sage');
    expect(slots[1].getAttribute('aria-hidden')).toBe('true');
    expect(el.textContent).toContain('Ranked for your profile as Comptable');
  });

  it('logs a like with its position and score, then shows the next card', () => {
    const ctx = open(ids(1, BATCH));
    swipe(ctx, 'like');
    const req = http.expectOne('/api/candidates/80/feedback');
    expect(req.request.body).toEqual({ offer_id: 1, action: 'like', position: 1, score: 0.6 });
    req.flush({ id: 1, candidate_id: 80, offer_id: 1, action: 'like', created_at: '' });
    ctx.fixture.detectChanges();
    expect(ctx.el.querySelector('.slot')!.textContent).toContain('Offer 2');
    expect(ctx.el.textContent).toContain('1 liked');
  });

  it('logs a pass as dismiss, also from the left arrow key', () => {
    const ctx = open(ids(1, BATCH));
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowLeft' }));
    vi.advanceTimersByTime(400);
    const req = http.expectOne('/api/candidates/80/feedback');
    expect(req.request.body.action).toBe('dismiss');
    req.flush({});
  });

  it('asks for more cards when three are left, without bringing back a seen one', () => {
    const ctx = open(ids(1, 4), BATCH);
    // The first answer had fewer than k offers: the catalog is exhausted, no refill.
    expect(ctx.deck.exhausted()).toBe(true);
    swipe(ctx, 'like');
    http.expectOne('/api/candidates/80/feedback').flush({});
    http.expectNone((r) => r.url.includes('recommendations'));
  });

  it('refills with k covering the cards still in the deck and the reactions on their way', () => {
    const ctx = open(ids(1, BATCH));
    for (let i = 0; i < 7; i++) swipe(ctx, 'like');   // 3 cards left, 7 reactions not answered yet
    const refill = http.expectOne((r) => r.url.includes('recommendations'));
    expect(refill.request.params.get('k')).toBe(String(3 + 7 + BATCH));
    // The server does not yet exclude the unanswered reactions: they come back and are skipped.
    refill.flush(page([...ids(1, 10), ...ids(11, 10)]));
    ctx.fixture.detectChanges();
    expect(ctx.deck.queue().map((i: any) => i.rank)).toEqual([8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20]);
    expect(ctx.deck.queue()[3].rec.offer_id).toBe(11);
    http.match('/api/candidates/80/feedback').forEach((r) => r.flush({}));
  });

  it('puts the card back on top when the reaction is not saved', () => {
    const ctx = open(ids(1, BATCH));
    swipe(ctx, 'like');
    http.expectOne('/api/candidates/80/feedback').flush('down', { status: 503, statusText: 'Down' });
    ctx.fixture.detectChanges();
    expect(ctx.el.querySelector('.slot')!.textContent).toContain('Offer 1');
    expect(ctx.deck.counts().like).toBe(0);
  });

  it('says so when every match has been seen', () => {
    const ctx = open(ids(1, 1));
    swipe(ctx, 'dismiss');
    http.expectOne('/api/candidates/80/feedback').flush({});
    ctx.fixture.detectChanges();
    expect(ctx.el.textContent).toContain('You have seen all your matches');
    expect(ctx.el.querySelector('.act--like')!.hasAttribute('disabled')).toBe(true);
  });

  it('tells an empty deck apart from a deck that was seen to the end', () => {
    const ctx = open([]);
    expect(ctx.el.textContent).toContain('No offer close to your profile yet');
    expect(ctx.el.textContent).not.toContain('You have seen all');
  });

  it('words a failed ranking for the candidate, with a way to try again', () => {
    TestBed.inject(CandidateSession).remember(80);
    const fixture = TestBed.createComponent(Matches);
    fixture.detectChanges();
    http.expectOne('/api/candidates/80').flush(candidate());
    http.expectOne(`/api/candidates/80/recommendations?k=${BATCH}`).flush('down', { status: 500, statusText: 'Down' });
    fixture.detectChanges();
    const ctx = { el: fixture.nativeElement as HTMLElement };
    expect(ctx.el.textContent).toContain('New matches could not be loaded');
    expect(ctx.el.textContent).not.toContain('API');
    expect(ctx.el.querySelector('km-state[role="alert"] button')).not.toBeNull();
  });

  const ok = (id: number, offer_id: number, action = 'like') =>
    ({ id, candidate_id: 80, offer_id, action, undoes: null, created_at: '' });

  it('saves with the up arrow and says where to find the offer', () => {
    const ctx = open(ids(1, BATCH));
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowUp' }));
    vi.advanceTimersByTime(400);
    const req = http.expectOne('/api/candidates/80/feedback');
    expect(req.request.body).toMatchObject({ offer_id: 1, action: 'save' });
    req.flush(ok(41, 1, 'save'));
    ctx.fixture.detectChanges();
    expect(document.body.textContent).toContain('Find it under Saved');
    expect(ctx.deck.counts().save).toBe(1);
  });

  it('opens the whole offer from the card and applies the reaction chosen there', () => {
    const ctx = open(ids(1, BATCH).map((o) => ({ ...o, details: {
      sector: 'Finance', work_mode: 'Sur site', salary: '1800', published_at: null, closes_at: null,
      languages: [], description: 'Tenir la comptabilité',
    } })));
    expect(ctx.el.querySelector('.slot')!.textContent).toContain('1,800 TND');
    (ctx.el.querySelector('.slot .details-btn') as HTMLButtonElement).click();
    ctx.fixture.detectChanges();
    const panel = document.querySelector('km-offer-panel') as HTMLElement;
    expect(panel.textContent).toContain('Tenir la comptabilité');

    // The keyboard belongs to the panel: an arrow must not swipe the card behind it.
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight' }));
    vi.advanceTimersByTime(400);
    http.expectNone('/api/candidates/80/feedback');

    (panel.querySelector('.act--like') as HTMLButtonElement).click();
    vi.advanceTimersByTime(400);
    ctx.fixture.detectChanges();
    const req = http.expectOne('/api/candidates/80/feedback');
    expect(req.request.body).toMatchObject({ offer_id: 1, action: 'like' });
    req.flush(ok(41, 1));
    ctx.fixture.detectChanges();
    expect(ctx.el.querySelector('.slot')!.textContent).toContain('Offer 2');
  });

  it('undoes the last reaction with its event id and brings the card back on top', () => {
    const ctx = open(ids(1, BATCH));
    swipe(ctx, 'like');
    http.expectOne('/api/candidates/80/feedback').flush(ok(41, 1));
    swipe(ctx, 'dismiss');
    http.expectOne('/api/candidates/80/feedback').flush(ok(42, 2, 'dismiss'));
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Backspace' }));
    http.expectOne('/api/candidates/80/feedback/42/undo').flush(ok(43, 2, 'undo'));
    ctx.deck.undo();
    http.expectOne('/api/candidates/80/feedback/41/undo').flush(ok(44, 1, 'undo'));
    ctx.fixture.detectChanges();
    expect(ctx.el.querySelector('.slot')!.textContent).toContain('Offer 1');
    expect(ctx.deck.counts()).toEqual({ like: 0, dismiss: 0, save: 0 });
    expect(ctx.deck.canUndo()).toBe(false);
  });

  it('waits for a reaction on its way before undoing it', () => {
    const ctx = open(ids(1, BATCH));
    swipe(ctx, 'like');
    const post = http.expectOne('/api/candidates/80/feedback');
    ctx.deck.undo();
    http.expectNone((r) => r.url.includes('/undo'));   // the event id is not known yet
    post.flush(ok(41, 1));
    http.expectOne('/api/candidates/80/feedback/41/undo').flush(ok(42, 1, 'undo'));
    expect(ctx.deck.front().rec.offer_id).toBe(1);
  });

  it('takes the card off again when the undo is not saved', () => {
    const ctx = open(ids(1, BATCH));
    swipe(ctx, 'like');
    http.expectOne('/api/candidates/80/feedback').flush(ok(41, 1));
    ctx.deck.undo();
    http.expectOne('/api/candidates/80/feedback/41/undo').flush('down', { status: 503, statusText: 'Down' });
    ctx.fixture.detectChanges();
    expect(ctx.deck.front().rec.offer_id).toBe(2);
    expect(ctx.deck.counts().like).toBe(1);
  });

  it('logs an open of the original offer and keeps the card', () => {
    const ctx = open(ids(1, BATCH));
    ctx.deck.opened(ctx.deck.front());
    const req = http.expectOne('/api/candidates/80/feedback');
    expect(req.request.body).toMatchObject({ offer_id: 1, action: 'open', position: 1 });
    req.flush(ok(41, 1, 'open'));
    expect(ctx.deck.front().rec.offer_id).toBe(1);
    expect(ctx.deck.canUndo()).toBe(false);
  });
});

describe('Matches deck with filters', () => {
  let http: HttpTestingController;

  beforeEach(() => {
    localStorage.clear();
    TestBed.configureTestingModule({
      providers: [
        provideRouter([{ path: 'matches', component: Matches }]),
        provideHttpClient(),
        provideHttpClientTesting(),
      ],
    });
    http = TestBed.inject(HttpTestingController);
    TestBed.inject(CandidateSession).remember(80);
  });

  afterEach(() => http.verify());

  /** Open /matches at `url` and answer the candidate; returns the first ranking request. */
  async function open(url: string) {
    const harness = await RouterTestingHarness.create(url);
    const deck = harness.routeDebugElement!.componentInstance as any;
    http.expectOne('/api/candidates/80').flush(candidate());
    const req = http.expectOne((r) => r.url === '/api/candidates/80/recommendations');
    return { harness, deck, req };
  }

  it('ranks the first deck with the filters of the address', async () => {
    const { req, harness } = await open('/matches?city=Tunis&city=Ariana&contract=CDI&min=50');
    expect(req.request.params.getAll('city')).toEqual(['Tunis', 'Ariana']);
    expect(req.request.params.getAll('contract')).toEqual(['CDI']);
    expect(req.request.params.get('min_score')).toBe('0.5');
    req.flush(page(ids(1, BATCH)));
    harness.detectChanges();
    const chips = [...harness.routeNativeElement!.querySelectorAll('.fchip')].map((c) => c.textContent!.trim());
    expect(chips).toEqual(['Tunisclose', 'Arianaclose', 'CDIclose', 'Score ≥ 50close']);
    expect(harness.routeNativeElement!.querySelector('.filters__badge')!.textContent!.trim()).toBe('4');
  });

  it('starts a new deck when a filter is removed, dropping the old ranking on its way', async () => {
    const { deck, req, harness } = await open('/matches?city=Tunis&contract=CDI');
    req.flush(page(ids(1, BATCH)));
    harness.detectChanges();
    deck.removeFilter({ kind: 'city', value: 'Tunis', label: 'Tunis' });
    await harness.fixture.whenStable();
    expect(TestBed.inject(Router).url).toBe('/matches?contract=CDI');
    const next = http.expectOne((r) => r.url === '/api/candidates/80/recommendations');
    expect(next.request.params.has('city')).toBe(false);
    expect(next.request.params.getAll('contract')).toEqual(['CDI']);
    expect(next.request.params.get('k')).toBe(String(BATCH));
    next.flush(page(ids(21, BATCH)));
    expect(deck.front().rec.offer_id).toBe(21);
    expect(deck.front().rank).toBe(1);
  });

  it('cancels a ranking still on its way when the filters change', async () => {
    const { deck, req } = await open('/matches?min=40');
    deck.clearFilters();
    await TestBed.inject(Router).navigated;
    await new Promise((r) => setTimeout(r));
    expect(req.cancelled).toBe(true);
    http.expectOne((r) => r.url === '/api/candidates/80/recommendations' && !r.params.has('min_score')).flush(page([]));
  });

  it('says when no offer passes the filters, and offers to change or clear them', async () => {
    const { req, harness } = await open('/matches?min=90');
    req.flush(page([]));
    harness.detectChanges();
    const text = harness.routeNativeElement!.textContent!;
    expect(text).toContain('No offer matches these filters');
    expect(text).toContain('reaches 90 / 100');
    expect(text).toContain('Clear filters');
  });

  it('opens the panel with the filter values, loaded once', async () => {
    const { deck, req } = await open('/matches');
    req.flush(page(ids(1, BATCH)));
    deck.openFilters();
    http.expectOne('/api/offers/facets').flush({ cities: [{ value: 'Tunis', count: 300 }], contract_types: [] });
    TestBed.tick();   // the dialog's translated text renders on the next change detection
    expect(document.body.textContent).toContain('Filter your matches');
    deck.dialog.closeAll();
    deck.openFilters();
    http.expectNone('/api/offers/facets');
    deck.dialog.closeAll();
  });
});
