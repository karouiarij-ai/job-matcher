import { provideHttpClient } from '@angular/common/http';
import { HttpEventType, HttpErrorResponse } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { vi } from 'vitest';

import { CandidateDetail } from '../../core/api/models';
import { CandidateSession } from '../../core/candidate-session';
import { fileProblem, parsingErrorMessage, stepIndex, uploadErrorMessage } from './cv-file';
import { Upload } from './upload';

const pdf = (bytes = 10, name = 'cv.pdf') => new File([new Uint8Array(bytes)], name);

function candidate(over: Partial<CandidateDetail> = {}): CandidateDetail {
  return {
    id: 80, cv_key: 'up_x', source: 'upload', status: 'processing', stage: 'queued', error: null,
    title: null, language: 'fr', location: null, years_of_experience: null, skills: [],
    experiences: [], experience_periods: [], education: [], languages: [], language_codes: [],
    readable_languages: [], summary: null, experience_text: null, ...over,
  };
}

describe('CV file checks', () => {
  it('accepts PDF and DOCX up to 5 MB', () => {
    expect(fileProblem(pdf())).toBeNull();
    expect(fileProblem(pdf(10, 'CV.DOCX'))).toBeNull();
    expect(fileProblem(pdf(10, 'cv.png'))).toContain('PDF or a Word');
    expect(fileProblem(pdf(6 * 2 ** 20))).toContain('limit is 5 MB');
    expect(fileProblem(pdf(0))).toContain('empty');
  });

  it('explains upload and parsing failures', () => {
    expect(uploadErrorMessage(new HttpErrorResponse({ status: 415 }))).toContain('not a real PDF');
    expect(uploadErrorMessage(new HttpErrorResponse({ status: 0 }))).toContain('could not be reached');
    expect(parsingErrorMessage('the local LLM (Ollama) did not answer')).toContain('not available right now');
    expect(parsingErrorMessage('interrupted: the server stopped')).toContain('restarted');
  });

  it('maps stages to steps', () => {
    expect(stepIndex('queued')).toBe(-1);
    expect(stepIndex('reading')).toBe(0);
    expect(stepIndex('embedding')).toBe(2);
  });
});

describe('Upload page', () => {
  let http: HttpTestingController;

  beforeEach(() => {
    vi.useFakeTimers();
    localStorage.clear();
    TestBed.configureTestingModule({
      imports: [Upload],
      providers: [provideRouter([]), provideHttpClient(), provideHttpClientTesting()],
    });
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => vi.useRealTimers());

  function start() {
    const fixture = TestBed.createComponent(Upload);
    fixture.detectChanges();
    return { fixture, page: fixture.componentInstance as any, el: fixture.nativeElement as HTMLElement };
  }

  it('rejects a wrong file without sending it', () => {
    const { fixture, page, el } = start();
    page.send(pdf(10, 'photo.jpg'));
    fixture.detectChanges();
    http.expectNone('/api/candidates');
    expect(el.querySelector('.problem')?.textContent).toContain('PDF or a Word');
  });

  it('follows the real stages until the profile is ready', () => {
    const { fixture, page, el } = start();
    page.send(pdf());
    const req = http.expectOne('/api/candidates');
    req.event({ type: HttpEventType.UploadProgress, loaded: 5, total: 10 });
    fixture.detectChanges();
    expect(el.querySelector('h1')?.textContent).toContain('Sending');

    req.flush(candidate(), { status: 202, statusText: 'Accepted' });
    expect(TestBed.inject(CandidateSession).id()).toBe(80);

    http.expectOne('/api/candidates/80').flush(candidate({ stage: 'understanding' }));
    fixture.detectChanges();
    expect(el.querySelector('h1')?.textContent).toContain('Reading your CV');
    expect(el.querySelectorAll('.steps li.is-done').length).toBe(1);
    expect(el.querySelector('.steps li.is-now strong')?.textContent).toContain('Understanding');

    vi.advanceTimersByTime(2000);
    http.expectOne('/api/candidates/80').flush(
      candidate({ status: 'ready', stage: null, title: 'Comptable', skills: ['Sage', 'Excel'],
                  years_of_experience: 4.2, languages: ['Français'] }));
    fixture.detectChanges();
    expect(el.querySelector('h1')?.textContent).toContain('Your profile is ready');
    expect(el.querySelector('.found')?.textContent).toContain('Comptable');
    expect(el.querySelectorAll('.chips li').length).toBe(2);

    vi.advanceTimersByTime(10_000);
    http.expectNone('/api/candidates/80');           // polling stopped
  });

  it('shows the parsing failure and forgets the failed CV', () => {
    const { fixture, page, el } = start();
    page.send(pdf());
    http.expectOne('/api/candidates').flush(candidate(), { status: 202, statusText: 'Accepted' });
    http.expectOne('/api/candidates/80').flush(
      candidate({ status: 'failed', stage: null, error: 'the local LLM (Ollama) did not answer' }));
    fixture.detectChanges();
    expect(el.querySelector('.problem')?.textContent).toContain('not available right now');
    expect(TestBed.inject(CandidateSession).hasCv()).toBe(false);
  });

  it('reuses the profile of a file uploaded before (200)', () => {
    const { fixture, page, el } = start();
    page.send(pdf());
    http.expectOne('/api/candidates').flush(candidate({ status: 'ready', stage: null }),
                                             { status: 200, statusText: 'OK' });
    http.expectOne('/api/candidates/80').flush(candidate({ status: 'ready', stage: null }));
    fixture.detectChanges();
    expect(el.querySelector('.lede')?.textContent).toContain('uploaded this exact file before');
  });
});
