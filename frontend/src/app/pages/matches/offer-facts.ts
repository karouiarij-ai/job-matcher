import { LanguageNeedOut, OfferDetailsOut } from '../../core/api/models';
import { formatDate, formatNumber, t } from '../../core/i18n/language';

/**
 * The practical facts of an offer (work mode, salary, dates, languages,
 * description) as the card and the details panel word them. Pure functions,
 * so the wording is tested without rendering anything.
 *
 * Keejob publishes these fields in French; the usual values are worded in
 * the interface language (French or English) and anything else is shown as
 * published.
 */

/** Languages with a name in the translation files (offers.languages.<code>), by ISO 639-1 code. */
export const KNOWN_LANGUAGES = ['fr', 'en', 'ar', 'de', 'it', 'es', 'pt', 'ru', 'tr', 'nl', 'zh'] as const;

/** A closing date this close is worth a warning on the card. */
export const CLOSING_SOON_DAYS = 7;
/** An offer published this recently is marked as new. */
export const NEW_DAYS = 3;

export function languageName(code: string): string {
  return (KNOWN_LANGUAGES as readonly string[]).includes(code) ? t(`offers.languages.${code}`) : code.toUpperCase();
}

/** Lower case, accents removed: "À distance" and "a distance" are the same value. */
function fold(text: string): string {
  return text.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase().trim();
}

/** Keejob's work modes (and their English forms) -> offers.workMode.<key>. */
const WORK_MODES: Record<string, 'onSite' | 'hybrid' | 'remote'> = {
  'sur site': 'onSite', 'presentiel': 'onSite', 'on site': 'onSite', 'on-site': 'onSite',
  'hybride': 'hybrid', 'hybrid': 'hybrid',
  'a distance': 'remote', 'teletravail': 'remote', 'remote': 'remote', 'full remote': 'remote',
};

export function workModeLabel(raw: string | null | undefined): string | null {
  if (!raw?.trim()) return null;
  const mode = WORK_MODES[fold(raw)];
  return mode ? t(`offers.workMode.${mode}`) : raw.trim();
}

/** Keejob's salary periods -> offers.period.<key>. */
const PERIODS: Record<string, string> = {
  mois: 'month', an: 'year', annee: 'year', jour: 'day', heure: 'hour', semaine: 'week',
};

/** Keejob's salary field: "800 - 1000 TND / Mois", "1500 DT", "1500". */
const SALARY = /^(\d[\d\s]*?)\s*(?:-\s*(\d[\d\s]*?))?\s*(?:TND|DT)?\s*(?:\/\s*(\p{L}+))?$/iu;

const amount = (text: string) => formatNumber(Number(text.replace(/\s/g, '')));

/**
 * The salary in the interface's language: "800 - 1000 TND / Mois" becomes
 * "800–1,000 TND / month" or "800–1 000 TND / mois". A value in another
 * shape is shown as published.
 * Placeholders ("Non communiqué", dummy amounts) are removed by the API.
 */
export function salaryLabel(raw: string | null | undefined): string | null {
  const value = raw?.trim();
  if (!value) return null;
  const m = SALARY.exec(value);
  if (!m) return value;
  const [, low, high, period] = m;
  const unit = period ? PERIODS[fold(period)] : undefined;
  if (period && !unit) return value;
  const range = high ? `${amount(low)}–${amount(high)}` : amount(low);
  return `${range} TND${unit ? ` / ${t(`offers.period.${unit}`)}` : ''}`;
}

/** Whole days from `today` to the ISO date `iso` (negative when it is past). */
export function daysUntil(iso: string, today: Date): number {
  const [y, m, d] = iso.slice(0, 10).split('-').map(Number);
  const target = Date.UTC(y, m - 1, d);
  const now = Date.UTC(today.getFullYear(), today.getMonth(), today.getDate());
  return Math.round((target - now) / 86_400_000);
}

/** "12 Nov" ("12 nov."), or "12 Nov 2025" when the year is not the current one. */
export function shortDate(iso: string, today: Date): string {
  const [y, m, d] = iso.slice(0, 10).split('-').map(Number);
  const date = new Date(Date.UTC(y, m - 1, d));
  const options: Intl.DateTimeFormatOptions = { day: 'numeric', month: 'short', timeZone: 'UTC' };
  if (y !== today.getFullYear()) options.year = 'numeric';
  return formatDate(date, options);
}

export interface DateLine {
  text: string;
  /** Closing: within CLOSING_SOON_DAYS (or past). Posting: within NEW_DAYS. */
  flag: boolean;
}

export function closingLine(iso: string | null | undefined, today: Date): DateLine | null {
  if (!iso) return null;
  const days = daysUntil(iso, today);
  if (days < 0) return { text: t('offers.closing.passed'), flag: true };
  if (days === 0) return { text: t('offers.closing.today'), flag: true };
  if (days === 1) return { text: t('offers.closing.tomorrow'), flag: true };
  if (days <= CLOSING_SOON_DAYS) return { text: t('offers.closing.inDays', { count: days }), flag: true };
  return { text: t('offers.closing.on', { date: shortDate(iso, today) }), flag: false };
}

export function postedLine(iso: string | null | undefined, today: Date): DateLine | null {
  if (!iso) return null;
  const days = Math.max(0, -daysUntil(iso, today));   // a date in the future (clock skew) reads as today
  const flag = days <= NEW_DAYS;
  if (days === 0) return { text: t('offers.posted.today'), flag };
  if (days === 1) return { text: t('offers.posted.yesterday'), flag };
  if (days < 7) return { text: t('offers.posted.daysAgo', { count: days }), flag };
  return { text: t('offers.posted.on', { date: shortDate(iso, today) }), flag };
}

/**
 * The relative part of a date on its own, for a row already labelled
 * "Posted" or "Closes": "Today", "3 days ago", "In 5 days", or null when the
 * date alone says it best (a week or more away).
 */
export function relativeDay(kind: 'posted' | 'closing', iso: string, today: Date): string | null {
  const days = daysUntil(iso, today);
  if (kind === 'posted') {
    const ago = Math.max(0, -days);
    if (ago === 0) return t('offers.relative.today');
    if (ago === 1) return t('offers.relative.yesterday');
    return ago < 7 ? t('offers.relative.daysAgo', { count: ago }) : null;
  }
  if (days < 0) return t('offers.relative.passed');
  if (days === 0) return t('offers.relative.today');
  if (days === 1) return t('offers.relative.tomorrow');
  return days <= CLOSING_SOON_DAYS ? t('offers.relative.inDays', { count: days }) : null;
}

export type GlanceTone = 'plain' | 'soon' | 'new' | 'warn';

/** One chip of the card's glance row. */
export interface GlanceChip {
  icon: string;
  text: string;
  tone: GlanceTone;
  /** Read by screen readers before the text, e.g. "Salary: ". */
  label: string;
}

/**
 * The few facts that change a decision at a glance: the salary when it is
 * given, a closing date that is near, a recent posting, and the languages
 * the offer asks for that the CV does not show. Everything else waits in
 * the details panel.
 */
export function glanceChips(details: OfferDetailsOut | null | undefined, today: Date): GlanceChip[] {
  if (!details) return [];
  const chips: GlanceChip[] = [];
  const salary = salaryLabel(details.salary);
  if (salary) chips.push({ icon: 'payments', text: salary, tone: 'plain', label: t('offers.glance.salary') });
  const closing = closingLine(details.closes_at, today);
  if (closing?.flag) chips.push({ icon: 'event_busy', text: closing.text, tone: 'soon', label: '' });
  const posted = postedLine(details.published_at, today);
  if (posted?.flag) chips.push({ icon: 'fiber_new', text: posted.text, tone: 'new', label: '' });
  // Arabic is not flagged: nearly every Tunisian offer lists it and many CVs
  // leave it out, the same reason it never blocks an offer. The panel still shows it.
  for (const need of unreadLanguages(details.languages).filter((n) => n.code !== 'ar')) {
    chips.push({ icon: 'translate', text: t('offers.glance.asksFor', { language: languageName(need.code) }), tone: 'warn',
                 label: t('offers.glance.notInCv') });
  }
  return chips;
}

/** Required languages the CV does not show. */
export function unreadLanguages(needs: LanguageNeedOut[] | null | undefined): LanguageNeedOut[] {
  return (needs ?? []).filter((n) => !n.candidate_reads);
}

/** The description split on blank lines; single line breaks stay inside a paragraph. */
export function paragraphs(text: string | null | undefined): string[] {
  return (text ?? '').split(/\n\s*\n/).map((p) => p.trim()).filter(Boolean);
}
