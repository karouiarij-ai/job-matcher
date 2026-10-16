import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { App } from './app';

describe('App shell', () => {
  beforeEach(() => {
    localStorage.clear();
    TestBed.configureTestingModule({
      imports: [App],
      providers: [provideRouter([]), provideHttpClient(), provideHttpClientTesting()],
    });
  });

  it('shows the brand and checks the API at startup', async () => {
    const fixture = TestBed.createComponent(App);
    await fixture.whenStable();
    const el = fixture.nativeElement as HTMLElement;
    expect(el.querySelector('.brand__word')?.textContent).toBe('khedma');
    TestBed.inject(HttpTestingController).expectOne('/api/health');
  });

  it('marks the API online when /health answers', async () => {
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
});
