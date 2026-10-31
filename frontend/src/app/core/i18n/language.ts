import { DOCUMENT } from '@angular/common';
import { Injectable, inject, signal } from '@angular/core';
import { Translation, TranslocoLoader, TranslocoService } from '@jsverse/transloco';
import { firstValueFrom, from, of } from 'rxjs';

import en from '../../../i18n/en.json';
import { formatPlurals } from './plural';

/**
 * French and English interface.
 *
 * Which language opens, from strongest to weakest:
 *  1. the account's choice (users.language, saved by PATCH /auth/me),
 *  2. the choice made on this device before signing in (localStorage),
 *  3. the browser's languages: the first French or English one.
 * A browser in neither (Arabic, for instance) opens in French: it is the
 * working language of the Tunisian job market, and of 94 % of the offers.
 *
 * Only the interface is translated. Offers and CVs stay as their authors
 * wrote them: a translated offer would no longer be the one the recruiter
 * published, and the matching itself is already cross-lingual.
 */
export type Lang = 'fr' | 'en';
export const LANGS: readonly Lang[] = ['fr', 'en'];
/** The name of each language in itself, as language pickers show it. */
export const LANG_NAMES: Record<Lang, string> = { fr: 'Français', en: 'English' };
const KEY = 'khedma.lang';
/** Locales for Intl: en-GB writes "12 Oct 2026", day before month, as Tunisia does. */
const LOCALE: Record<Lang, string> = { fr: 'fr-FR', en: 'en-GB' };

/** The language shown now. A signal, so text computed in code follows a switch. */
const active = signal<Lang>('en');
export const activeLang = active.asReadonly();

export function isLang(value: unknown): value is Lang {
  return value === 'fr' || value === 'en';
}

/** The first French or English entry of the browser's list; French when there is none. */
export function browserLang(languages: readonly string[] | undefined): Lang {
  for (const tag of languages ?? []) {
    const base = tag.toLowerCase().split('-')[0];
    if (isLang(base)) return base;
  }
  return 'fr';
}

/** English is part of the app bundle (it is also the fallback); French loads on first use. */
@Injectable({ providedIn: 'root' })
export class TranslationLoader implements TranslocoLoader {
  getTranslation(lang: string) {
    return lang === 'fr' ? from(import('../../../i18n/fr.json').then((m) => m.default as Translation)) : of(en);
  }
}

@Injectable({ providedIn: 'root' })
export class LanguageService {
  private readonly transloco = inject(TranslocoService);
  private readonly doc = inject(DOCUMENT);
  readonly lang = activeLang;

  constructor() {
    translator = this.transloco;
  }

  /** At start-up, before the first page: the device's choice, or the browser's. */
  init(): Promise<void> {
    return this.use(read() ?? browserLang(this.doc.defaultView?.navigator.languages));
  }

  /** The person picked a language: shown now and remembered on this device. */
  choose(lang: Lang): Promise<void> {
    write(lang);
    return this.use(lang);
  }

  /** Signed in: the account's language wins; an account without one keeps the current language. */
  adopt(lang: Lang | null): Promise<void> {
    if (!lang) return Promise.resolve();
    write(lang);
    return this.use(lang);
  }

  /** Loads the translation first, so a switch never shows keys or half a page in each language. */
  private async use(lang: Lang): Promise<void> {
    await firstValueFrom(this.transloco.load(lang));
    this.transloco.setActiveLang(lang);
    active.set(lang);
    this.doc.documentElement.lang = lang;
  }
}

let translator: TranslocoService | null = null;

/** Tests only: back to English between tests (the signal outlives each TestBed). */
export function resetLanguageForTests(): void {
  active.set('en');
  translator = null;
}

/**
 * Text written in TypeScript (labels built by functions, messages for
 * errors): the same keys as the templates. Reading `activeLang` makes a
 * computed() that calls t() follow a language switch.
 *
 * Before Transloco starts (pure-function unit tests), English is read
 * straight from en.json, so those tests need no Angular set-up.
 */
export function t(key: string, params?: Record<string, unknown>): string {
  const lang = active();
  if (translator) return translator.translate(key, params, lang);
  const value = key.split('.').reduce<unknown>((node, part) => (node as Record<string, unknown> | undefined)?.[part], en);
  if (typeof value !== 'string') return key;
  return formatPlurals(value, params, 'en').replace(/\{\{\s*(\w+)\s*\}\}/g, (_, name) => String(params?.[name] ?? ''));
}

/** A number written for the interface language: 1,234.5 or 1 234,5. */
export function formatNumber(value: number, options?: Intl.NumberFormatOptions): string {
  return new Intl.NumberFormat(LOCALE[active()], options).format(value);
}

/** A date written for the interface language: 12 Oct or 12 oct. */
export function formatDate(value: Date, options: Intl.DateTimeFormatOptions): string {
  return new Intl.DateTimeFormat(LOCALE[active()], options).format(value);
}

/** The locale id for Angular pipes (DecimalPipe needs registered locale data for French). */
export function localeId(lang: Lang): string {
  return lang === 'fr' ? 'fr' : 'en-GB';
}

function read(): Lang | null {
  try {
    const value = localStorage.getItem(KEY);
    return isLang(value) ? value : null;
  } catch {
    return null;
  }
}

function write(lang: Lang): void {
  try {
    localStorage.setItem(KEY, lang);
  } catch {
    // Storage blocked: the choice lasts until the page reloads (and stays on the account).
  }
}
