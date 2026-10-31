import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { TranslocoService } from '@jsverse/transloco';

import en from '../../../i18n/en.json';
import fr from '../../../i18n/fr.json';
import { AuthService } from '../auth';
import { LanguageService, activeLang, browserLang, formatNumber, t } from './language';
import { formatPlurals } from './plural';

function keys(node: unknown, prefix = ''): string[] {
  return Object.entries(node as Record<string, unknown>).flatMap(([k, v]) =>
    typeof v === 'object' && v !== null ? keys(v, `${prefix}${k}.`) : [`${prefix}${k}`]);
}

describe('translation files', () => {
  it('have the same keys in French and English', () => {
    expect(keys(fr).sort()).toEqual(keys(en).sort());
  });

  it('use the same parameters in French and English (a plural may replace a plain {{ count }})', () => {
    const params = (s: string) => [...new Set([...s.matchAll(/\{\{\s*(\w+)\s*\}\}|\{\s*(\w+)\s*,\s*plural/g)]
      .map((m) => m[1] ?? m[2]))].sort();
    for (const key of keys(en)) {
      const get = (d: unknown) => key.split('.').reduce<unknown>((n, p) => (n as Record<string, unknown>)[p], d) as string;
      expect(params(get(fr)), key).toEqual(params(get(en)));
    }
  });

  it('have no empty text', () => {
    for (const [lang, dict] of [['en', en], ['fr', fr]] as const) {
      for (const key of keys(dict)) {
        const value = key.split('.').reduce<unknown>((n, p) => (n as Record<string, unknown>)[p], dict);
        expect(String(value).trim(), `${lang}: ${key}`).not.toBe('');
      }
    }
  });
});

describe('plurals', () => {
  const text = '{count, plural, =0 {No offer} one {# offer} other {# offers}}';

  it('picks the exact form, then the language category', () => {
    expect(formatPlurals(text, { count: 0 }, 'en')).toBe('No offer');
    expect(formatPlurals(text, { count: 1 }, 'en')).toBe('1 offer');
    expect(formatPlurals(text, { count: 1234 }, 'en')).toBe('1,234 offers');
  });

  it('follows French rules: 1.5 is singular, numbers use French separators', () => {
    const years = '{count, plural, one {# an} other {# ans}}';
    expect(formatPlurals(years, { count: 1.5 }, 'fr')).toBe('1,5 an');
    expect(formatPlurals(years, { count: 3 }, 'fr')).toBe('3 ans');
  });

  it('leaves the text alone without the parameter, and keeps the text around it', () => {
    expect(formatPlurals(text, {}, 'en')).toBe(text);
    expect(formatPlurals(`Top: ${text}.`, { count: 2 }, 'en')).toBe('Top: 2 offers.');
  });
});

describe('browser language', () => {
  it('takes the first French or English entry, French when there is none', () => {
    expect(browserLang(['en-US', 'fr'])).toBe('en');
    expect(browserLang(['ar-TN', 'fr-FR', 'en'])).toBe('fr');
    expect(browserLang(['ar-TN'])).toBe('fr');
    expect(browserLang(undefined)).toBe('fr');
  });
});

describe('t() before Angular starts', () => {
  it('reads English from en.json, with parameters and plurals', () => {
    expect(t('common.tryAgain')).toBe('Try again');
    expect(t('common.offers', { count: 3 })).toBe('3 offers');
    expect(t('no.such.key')).toBe('no.such.key');
  });
});

describe('LanguageService', () => {
  beforeEach(() => localStorage.clear());

  it('switches the interface, <html lang>, number formats and remembers the choice', async () => {
    const language = TestBed.inject(LanguageService);
    await language.choose('fr');
    expect(activeLang()).toBe('fr');
    expect(document.documentElement.lang).toBe('fr');
    expect(TestBed.inject(TranslocoService).getActiveLang()).toBe('fr');
    expect(t('common.tryAgain')).toBe('Réessayer');
    expect(t('common.years', { count: 2 })).toBe('2 ans');
    expect(formatNumber(1234.5)).toBe('1 234,5');
    expect(localStorage.getItem('khedma.lang')).toBe('fr');
  });

  it('lets the account language win, and keeps the current one when the account has none', async () => {
    const language = TestBed.inject(LanguageService);
    await language.choose('fr');
    await language.adopt(null);
    expect(activeLang()).toBe('fr');
    await language.adopt('en');
    expect(activeLang()).toBe('en');
  });
});

describe('choosing the language while signed in', () => {
  beforeEach(() => {
    localStorage.clear();
    TestBed.configureTestingModule({ providers: [provideHttpClient(), provideHttpClientTesting()] });
  });

  it('saves it with the account (PATCH /auth/me)', async () => {
    const auth = TestBed.inject(AuthService);
    const http = TestBed.inject(HttpTestingController);
    auth.signIn('a@b.tn', 'long enough').subscribe();
    http.expectOne('/api/auth/login').flush({ id: 1, email: 'a@b.tn', role: 'candidate', language: null, created_at: '' });
    http.expectOne('/api/candidates').flush([]);

    auth.chooseLanguage('fr');
    const req = http.expectOne('/api/auth/me');
    expect(req.request.method).toBe('PATCH');
    expect(req.request.body).toEqual({ language: 'fr' });
    req.flush({ id: 1, email: 'a@b.tn', role: 'candidate', language: 'fr', created_at: '' });
    expect(auth.user()?.language).toBe('fr');
    http.verify();
  });

  it('does not call the API for a guest', () => {
    const auth = TestBed.inject(AuthService);
    auth.chooseLanguage('fr');
    TestBed.inject(HttpTestingController).expectNone('/api/auth/me');
  });
});

describe('French wording of computed text', () => {
  beforeEach(async () => {
    localStorage.clear();
    await TestBed.inject(LanguageService).choose('fr');
  });

  it('words salaries, dates and work modes the French way', async () => {
    const { salaryLabel, workModeLabel, closingLine, postedLine } = await import('../../pages/matches/offer-facts');
    const today = new Date(2026, 9, 26);
    expect(salaryLabel('800 - 1000 TND / Mois')).toBe('800–1 000 TND / mois');
    expect(workModeLabel('Télétravail')).toBe('À distance');
    expect(closingLine('2026-10-29', today)?.text).toBe('Clôture dans 3 jours');
    expect(postedLine('2026-10-25', today)?.text).toBe('Publiée hier');
  });

  it('explains requirements and coverage in French, with French plurals and decimals', async () => {
    const { experienceLine, coverageSentence, rangeText } = await import('../../pages/matches/match-explain');
    expect(rangeText(1, null)).toBe('au moins 1 an');
    expect(rangeText(3, 5)).toBe('3 à 5 ans');
    expect(experienceLine({ min_years: 5, max_years: null, candidate_years: 3.2, fit: 0.6, penalty: 0.05 }).text)
      .toBe('Demande : au moins 5 ans. Vous avez : 3,2.');
    const skill = (s: string) => ({ skill: s, via: 'list' as const, cv_skill: s });
    expect(coverageSentence({ coverage: 1, matched: [skill('A'), skill('B')], missing: [], matched_nice: [], missing_nice: [] }))
      .toBe('Vous avez les deux compétences requises');
  });

  it('names months and durations in French on the profile', async () => {
    const { monthLabel, durationLabel } = await import('../../pages/profile/profile-form');
    expect(monthLabel('2023-08')).toBe('août 2023');
    expect(durationLabel(27)).toBe('2 ans 3 mois');
    expect(durationLabel(1)).toBe('1 mois');
  });
});
