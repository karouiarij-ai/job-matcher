import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { Component } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';

import { App } from './app';
import { AuthService } from './core/auth';
import { CandidateSession } from './core/candidate-session';
import { PwaService } from './core/pwa';

@Component({ template: '' })
class Blank {}

const ADMIN = { id: 1, email: 'admin@khedma.tn', role: 'admin', language: null, created_at: '' };
const CANDIDATE = { id: 3, email: 'a@b.tn', role: 'candidate', language: null, created_at: '' };

describe('App shell', () => {
  beforeEach(() => {
    localStorage.clear();
    TestBed.configureTestingModule({
      imports: [App],
      providers: [
        provideRouter([{ path: 'sign-in', component: Blank }, { path: 'matches', component: Blank }]),
        provideHttpClient(),
        provideHttpClientTesting(),
      ],
    });
  });

  /** Signs in through the API mock, with or without a CV on the account. */
  function signIn(user: typeof ADMIN, cvs: unknown[] = []) {
    const http = TestBed.inject(HttpTestingController);
    TestBed.inject(AuthService).signIn(user.email, 'x').subscribe();
    http.expectOne('/api/auth/login').flush(user);
    http.expectOne('/api/candidates').flush(cvs);
  }

  it('shows the brand and checks the API at startup', async () => {
    const fixture = TestBed.createComponent(App);
    await fixture.whenStable();
    const el = fixture.nativeElement as HTMLElement;
    expect(el.querySelector('.brand__word')?.textContent).toBe('khedma');
    TestBed.inject(HttpTestingController).expectOne('/api/health');
  });

  it('marks the API online when /health answers (admins only)', async () => {
    signIn(ADMIN);
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    TestBed.inject(HttpTestingController)
      .expectOne('/api/health')
      .flush({ status: 'ok', postgres: '16.4', pgvector: '0.7.4', models: ['a', 'b'] });
    await fixture.whenStable();
    const chip = (fixture.nativeElement as HTMLElement).querySelector('.api');
    expect(chip?.getAttribute('data-state')).toBe('online');
    expect(chip?.textContent).toContain('API connected');
  });

  it('marks the API offline when /health fails', async () => {
    signIn(ADMIN);
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    TestBed.inject(HttpTestingController)
      .expectOne('/api/health')
      .flush('down', { status: 502, statusText: 'Bad Gateway' });
    await fixture.whenStable();
    const chip = (fixture.nativeElement as HTMLElement).querySelector('.api');
    expect(chip?.getAttribute('data-state')).toBe('offline');
  });

  it('hides the candidate navigation until a CV is uploaded', async () => {
    const fixture = TestBed.createComponent(App);
    await fixture.whenStable();
    expect((fixture.nativeElement as HTMLElement).querySelector('nav')).toBeNull();
  });

  it('does not show the API status to guests and candidates', async () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    await fixture.whenStable();
    expect((fixture.nativeElement as HTMLElement).querySelector('.api')).toBeNull();

    signIn(CANDIDATE, [{ id: 9, status: 'ready' }]);
    fixture.detectChanges();
    expect((fixture.nativeElement as HTMLElement).querySelector('.api')).toBeNull();
  });

  it('shows the tab bar with the three candidate pages once there is a CV', async () => {
    signIn(CANDIDATE, [{ id: 9, status: 'ready' }]);
    const fixture = TestBed.createComponent(App);
    await TestBed.inject(Router).navigateByUrl('/matches');
    fixture.detectChanges();
    await fixture.whenStable();
    const el = fixture.nativeElement as HTMLElement;
    const tabs = [...el.querySelectorAll('.tabs .tab')];
    expect(tabs.map((t) => t.querySelector('.tab__label')!.textContent!.trim())).toEqual(['Matches', 'Saved', 'Profile']);
    expect(tabs[0].getAttribute('aria-current')).toBe('page');
    expect(el.classList.contains('has-tabs')).toBe(true);
  });

  it('has no tab bar without a CV', async () => {
    signIn(CANDIDATE, []);
    expect(TestBed.inject(CandidateSession).hasCv()).toBe(false);
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    await fixture.whenStable();
    expect((fixture.nativeElement as HTMLElement).querySelector('.tabs')).toBeNull();
  });

  it('hides the Sign in button on the sign-in page itself', async () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    const el = fixture.nativeElement as HTMLElement;
    expect(el.querySelector('.sign-in')).not.toBeNull();
    await TestBed.inject(Router).navigateByUrl('/sign-in?next=%2Fsaved');
    fixture.detectChanges();
    await fixture.whenStable();
    expect(el.querySelector('.sign-in')).toBeNull();
  });

  it('covers the page with an offline screen while there is no network, and keeps the page', async () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    await fixture.whenStable();
    const el = fixture.nativeElement as HTMLElement;
    const pwa = TestBed.inject(PwaService);
    pwa.online.set(false);
    fixture.detectChanges();
    expect(el.textContent).toContain('You are offline');
    expect(el.querySelector('.page__content')!.classList.contains('is-hidden')).toBe(true);
    pwa.online.set(true);
    fixture.detectChanges();
    expect(el.textContent).not.toContain('You are offline');
    expect(el.querySelector('.page__content')!.classList.contains('is-hidden')).toBe(false);
  });
});
