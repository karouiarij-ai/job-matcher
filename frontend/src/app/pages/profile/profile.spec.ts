import { provideHttpClient, HttpErrorResponse } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';
import { vi } from 'vitest';

import { CandidateDetail } from '../../core/api/models';
import { CandidateSession } from '../../core/candidate-session';
import { Profile, saveErrorMessage } from './profile';
import {
  addItems,
  durationLabel,
  emptyExperience,
  changedParts,
  formOf,
  hasProblems,
  isDirty,
  periodProblem,
  problemsOf,
  splitItems,
  toUpdate,
  yearsOf,
} from './profile-form';

/** Same reference date as tests/test_profile_edit.py, so the expected years are the server's. */
const TODAY = new Date(2026, 9, 12);

function candidate(over: Partial<CandidateDetail> = {}): CandidateDetail {
  return {
    id: 80, cv_key: 'up_x', source: 'upload', status: 'ready', stage: null, error: null,
    title: 'Data analyst', language: 'fr', location: 'Tunis', years_of_experience: 2,
    skills: ['Python', 'SQL'],
    experiences: [{ title: 'Analyst', company: 'Acme', start: '2020-01', end: '2021-12' }],
    experience_periods: [{ start: '2020-01', end: '2021-12' }], education: ['Licence'],
    languages: ['Français', 'Anglais'], language_codes: ['fr', 'en'], readable_languages: ['fr', 'en'],
    summary: null, experience_text: 'Analyst at Acme 2020 - 2021', ...over,
  };
}

describe('Years of experience (same cases as tests/test_profile_edit.py)', () => {
  it('counts overlapping periods once', () => {
    expect(yearsOf([{ start: '2020-01', end: '2020-12' }, { start: '2020-06', end: '2021-05' }], TODAY)).toBe(1.4);
  });

  it('counts an open period up to the current month', () => {
    expect(yearsOf([{ start: '2026-01', end: null }], TODAY)).toBe(0.8);
  });

  it('clips an end after today', () => {
    expect(yearsOf([{ start: '2026-09', end: '2027-06' }], TODAY)).toBe(0.2);
  });

  it('is unknown without a valid period', () => {
    expect(yearsOf([], TODAY)).toBeNull();
    expect(yearsOf([{ start: '2027-01', end: null }], TODAY)).toBeNull();
  });

  it('merges back-to-back periods and matches the edit test (82 months)', () => {
    expect(yearsOf([{ start: '2020-01', end: '2021-12' }, { start: '2022-01', end: null }], TODAY)).toBe(6.8);
  });

  it('describes durations in words', () => {
    expect(durationLabel(8)).toBe('8 months');
    expect(durationLabel(12)).toBe('1 year');
    expect(durationLabel(27)).toBe('2 years 3 months');
  });

  it('ignores rows that are not finished yet', () => {
    expect(yearsOf([{ start: '2020-01', end: '2020-12' }, { start: '', end: null }], TODAY)).toBe(1);
  });
});

describe('Period checks', () => {
  it('explains each problem', () => {
    expect(periodProblem({ start: '', end: null }, TODAY)).toContain('Start month');
    expect(periodProblem({ start: '2020-01', end: '' }, TODAY)).toContain('Still there');
    expect(periodProblem({ start: '2027-01', end: null }, TODAY)).toContain('future');
    expect(periodProblem({ start: '2023-05', end: '2023-01' }, TODAY)).toContain('before the start');
    expect(periodProblem({ start: '2023-05', end: '2023-05' }, TODAY)).toBeNull();
  });
});

describe('Chip lists', () => {
  it('splits a pasted list', () => {
    expect(splitItems(' Python,  SQL ;Power   BI\n\n')).toEqual(['Python', 'SQL', 'Power BI']);
  });

  it('skips case-insensitive duplicates, long items and overflow, keeping the order', () => {
    const r = addItems(['Python'], 'python, Docker, ' + 'x'.repeat(61) + ', Git', 2);
    expect(r.list).toEqual(['Python', 'Docker']);
    expect(r.duplicates).toEqual(['python']);
    expect(r.tooLong).toHaveLength(1);
    expect(r.overflow).toEqual(['Git']);
  });

  it('keeps punctuation the candidate typed', () => {
    expect(addItems([], 'C#, .NET', 60).list).toEqual(['C#', '.NET']);
  });
});

describe('Whole form', () => {
  it('round-trips a saved profile without changes', () => {
    const c = candidate();
    const f = formOf(c);
    expect(isDirty(f, c)).toBe(false);
    expect(toUpdate(f)).toEqual({
      title: 'Data analyst', location: 'Tunis', skills: ['Python', 'SQL'],
      experiences: [{ title: 'Analyst', company: 'Acme', start: '2020-01', end: '2021-12' }],
      education: ['Licence'], languages: ['Français', 'Anglais'],
    });
  });

  it('cleans spaces and sends empty texts as null', () => {
    const f = { ...formOf(candidate()), title: '  ', location: ' La   Marsa ' };
    expect(toUpdate(f).title).toBeNull();
    expect(toUpdate(f).location).toBe('La Marsa');
  });

  it('names what changed', () => {
    const c = candidate();
    const f = formOf(c);
    f.skills = ['Python'];
    f.experiences[0].start = '';
    expect(changedParts(f, c)).toEqual(['skills', 'years of experience']);
    f.experiences[0].company = 'Acme SA';
    expect(changedParts(f, c)).toContain('positions');
  });

  it('sends a position without dates as null dates, and a current job with end null', () => {
    const f = formOf(candidate());
    f.experiences.push({ ...emptyExperience(), title: 'Freelance' });
    f.experiences.push({ ...emptyExperience(), title: 'Data scientist', start: '2022-01', end: null });
    expect(toUpdate(f).experiences.slice(1)).toEqual([
      { title: 'Freelance', company: null, start: null, end: null },
      { title: 'Data scientist', company: null, start: '2022-01', end: null },
    ]);
  });

  it('checks the dates of each position', () => {
    const f = formOf(candidate());
    f.experiences[0].end = '';
    expect(problemsOf(f, true, TODAY).dates[0]).toContain('Still there');
    f.experiences[0] = { ...f.experiences[0], start: '', end: null };
    expect(problemsOf(f, true, TODAY).dates[0]).toContain('Start month missing');
    f.experiences[0] = { ...f.experiences[0], start: '', end: '' };
    expect(problemsOf(f, true, TODAY).dates[0]).toBeNull();      // no dates at all is fine
  });

  it('asks to name dates found in the CV without a job', () => {
    const f = formOf(candidate({ experiences: [{ title: '', company: null, start: '2019-01', end: '2019-06' }] }));
    expect(problemsOf(f, true, TODAY).experiences[0]).toContain('job title these dates belong to');
  });

  it('flags an empty profile only when the CV has no text of its own', () => {
    const f = { ...formOf(candidate()), title: '', skills: [] };
    expect(problemsOf(f, false, TODAY).empty).toContain('job title or a skill');
    expect(problemsOf(f, true, TODAY).empty).toBeNull();
  });

  it('requires a title on each position', () => {
    const f = formOf(candidate());
    f.experiences[0].title = ' ';
    const p = problemsOf(f, true, TODAY);
    expect(p.experiences[0]).toContain('job title');
    expect(hasProblems(p)).toBe(true);
  });

  it('explains save failures', () => {
    expect(saveErrorMessage(new HttpErrorResponse({ status: 409 }))).toContain('still being read');
    expect(saveErrorMessage(new HttpErrorResponse({ status: 422, error: { detail: 'needs a title' } })))
      .toContain('needs a title');
    expect(saveErrorMessage(new HttpErrorResponse({ status: 0 }))).toContain('still here');
  });
});

describe('Profile page', () => {
  let http: HttpTestingController;

  beforeEach(() => {
    localStorage.clear();
    TestBed.configureTestingModule({
      imports: [Profile],
      providers: [provideRouter([]), provideHttpClient(), provideHttpClientTesting()],
    });
    http = TestBed.inject(HttpTestingController);
  });

  function start(id: number | null = 80) {
    if (id !== null) TestBed.inject(CandidateSession).remember(id);
    const fixture = TestBed.createComponent(Profile);
    fixture.detectChanges();
    return { fixture, page: fixture.componentInstance as any, el: fixture.nativeElement as HTMLElement };
  }

  it('asks for a CV when this browser has none', () => {
    const { el } = start(null);
    http.expectNone('/api/candidates/80');
    expect(el.textContent).toContain('No profile yet');
  });

  it('shows the parsed profile and saves only when something changed', () => {
    const { fixture, page, el } = start();
    http.expectOne('/api/candidates/80').flush(candidate());
    fixture.detectChanges();
    expect(el.textContent).toContain('Saved. Your matches use this profile.');
    expect(el.querySelectorAll('mat-chip-row')).toHaveLength(2 + 1 + 2);   // skills, degree, languages

    const nav = vi.spyOn(TestBed.inject(Router), 'navigateByUrl').mockResolvedValue(true);
    page.save(true);                       // nothing changed: straight to the deck
    http.expectNone({ method: 'PUT' });
    expect(nav).toHaveBeenCalledWith('/matches');

    page.patch({ skills: ['Python', 'SQL', 'Docker'] });
    fixture.detectChanges();
    expect(el.textContent).toContain('Not saved yet: skills');
    expect(page.canLeave()).toBe(false);

    page.save(false);
    const req = http.expectOne('/api/candidates/80/profile');
    expect(req.request.method).toBe('PUT');
    expect(req.request.body.skills).toEqual(['Python', 'SQL', 'Docker']);
    expect(req.request.body.experiences[0]).not.toHaveProperty('key');
    req.flush(candidate({ skills: ['Python', 'SQL', 'Docker'] }));
    fixture.detectChanges();
    expect(page.canLeave()).toBe(true);
    expect(el.textContent).toContain('Saved. Your matches use this profile.');
  });

  it('updates the years live and blocks a save with broken dates', () => {
    const { fixture, page, el } = start();
    http.expectOne('/api/candidates/80').flush(candidate());
    const job = (start: string, end: string) => ({ title: 'Job', company: null, start, end, key: Math.random() });
    page.patch({ experiences: [...page.form().experiences, job('2022-01', '2022-12')] });
    fixture.detectChanges();
    expect(el.querySelector('.years strong')?.textContent).toBe('3');
    expect(el.textContent).toContain('Was 2 years');

    page.patch({ experiences: [...page.form().experiences, job('2024-01', '2023-01')] });
    page.save(true);
    fixture.detectChanges();
    http.expectNone('/api/candidates/80/profile');
    expect(el.querySelector('km-positions .problem')?.textContent).toContain('before the start');
  });

  it('keeps the corrections when the save fails', () => {
    const { fixture, page, el } = start();
    http.expectOne('/api/candidates/80').flush(candidate());
    page.patch({ title: 'Data scientist' });
    page.save(false);
    http.expectOne('/api/candidates/80/profile').flush('', { status: 500, statusText: 'Error' });
    fixture.detectChanges();
    expect(page.form().title).toBe('Data scientist');
    expect(el.querySelector('.problem')?.textContent).toContain('error 500');
  });

  it('forgets an id the server no longer knows', () => {
    const { fixture, el } = start();
    http.expectOne('/api/candidates/80').flush('', { status: 404, statusText: 'Not Found' });
    fixture.detectChanges();
    expect(TestBed.inject(CandidateSession).id()).toBeNull();
    expect(el.textContent).toContain('No profile yet');
  });
});
