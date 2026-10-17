import { CandidateDetail, ExperienceOut, Period, ProfileUpdate } from '../../core/api/models';

/**
 * The profile review form: its state, its checks, and the rules that turn it
 * into a PUT /candidates/{id}/profile body.
 *
 * Everything here is plain functions on plain data, so it is tested without
 * a browser. The rules mirror the backend (backend/app/schemas.py for the
 * limits, backend/ml/profile_edit.py for duplicates and years of experience):
 * the page can then warn before sending, and the years shown while editing
 * are the years the server will compute. The server stays the authority: it
 * applies the same rules again on save.
 */

/** Same limits as ProfileUpdate in backend/app/schemas.py. */
export const LIMITS = {
  skills: 60,
  experiences: 30,
  education: 10,
  languages: 10,
  item: 60,     // characters per skill, degree or language
  text: 200,    // characters per title, location, company
} as const;

/**
 * One position as edited. Its dates use the same convention as the API with
 * '' for "not chosen yet": start '' means no dates; a start with end null
 * means "I still work here"; a start with end '' is unfinished.
 */
export interface ExperienceRow {
  title: string;
  company: string | null;
  start: string;
  end: string | null;
  /** Stable key for @for tracking while rows are added and removed. */
  key: number;
}

export interface ProfileForm {
  title: string;
  location: string;
  skills: string[];
  experiences: ExperienceRow[];
  education: string[];
  languages: string[];
}

let nextKey = 1;
const key = () => nextKey++;

export function formOf(c: CandidateDetail): ProfileForm {
  return {
    title: c.title ?? '',
    location: c.location ?? '',
    skills: [...c.skills],
    experiences: c.experiences.map((e) => rowOf(e)),
    education: [...c.education],
    languages: [...c.languages],
  };
}

function rowOf(e: ExperienceOut): ExperienceRow {
  return { title: e.title, company: e.company, start: e.start ?? '', end: e.start ? e.end : '', key: key() };
}

export function emptyExperience(): ExperienceRow {
  return { title: '', company: null, start: '', end: '', key: key() };
}

/** The position's dates as a period, or null when it has none (start ''). */
export function periodOfRow(e: ExperienceRow): Period | null {
  return e.start ? { start: e.start, end: e.end } : null;
}

/** What is wrong with a position's dates, or null (no dates at all is fine). */
export function datesProblem(e: ExperienceRow, today = new Date()): string | null {
  if (!e.start) return e.end === null ? 'Start month missing, or turn off "I still work here".' : null;
  return periodProblem({ start: e.start, end: e.end }, today);
}

/** The dated positions' periods: what the years of experience are computed from. */
export function periodsOf(rows: ExperienceRow[]): Period[] {
  return rows.map(periodOfRow).filter((p): p is Period => p !== null);
}

// ---------------------------------------------------------------- text lists

/** Collapse runs of spaces, as the backend's _unique and _text do. */
export function squash(value: string): string {
  return value.split(/\s+/).filter(Boolean).join(' ');
}

/**
 * Split what the candidate typed or pasted into items: commas, semicolons and
 * new lines separate skills, so a pasted list ("Python, SQL; Docker") becomes
 * three chips at once.
 */
export function splitItems(raw: string): string[] {
  return raw.split(/[,;\n]/).map(squash).filter(Boolean);
}

/**
 * Add items to a list: case-insensitive duplicates are skipped and the order
 * is kept (backend/ml/profile_edit.py _unique). Returns the new list and what
 * was refused, so the page can say why a chip did not appear.
 */
export function addItems(
  list: string[],
  raw: string,
  max: number,
): { list: string[]; duplicates: string[]; tooLong: string[]; overflow: string[] } {
  const out = [...list];
  const seen = new Set(out.map((s) => s.toLocaleLowerCase()));
  const duplicates: string[] = [];
  const tooLong: string[] = [];
  const overflow: string[] = [];
  for (const item of splitItems(raw)) {
    if (item.length > LIMITS.item) tooLong.push(item);
    else if (seen.has(item.toLocaleLowerCase())) duplicates.push(item);
    else if (out.length >= max) overflow.push(item);
    else {
      out.push(item);
      seen.add(item.toLocaleLowerCase());
    }
  }
  return { list: out, duplicates, tooLong, overflow };
}

// ---------------------------------------------------------------- periods

const MONTH = /^(19|20)\d{2}-(0[1-9]|1[0-2])$/;

/** 'YYYY-MM' -> year * 12 + month - 1, the index of backend/processing/cv_dates.py. */
export function monthIndex(label: string): number {
  const [year, month] = label.split('-').map(Number);
  return year * 12 + month - 1;
}

export function currentMonth(today = new Date()): string {
  return `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}`;
}

/** What is wrong with a period row, or null. */
export function periodProblem(p: Period, today = new Date()): string | null {
  if (!MONTH.test(p.start)) return 'Start month missing (YYYY-MM).';
  if (p.end !== null && !MONTH.test(p.end)) return 'End month missing (YYYY-MM), or tick "Still there".';
  const now = monthIndex(currentMonth(today));
  if (monthIndex(p.start) > now) return 'The start is in the future.';
  if (p.end !== null && monthIndex(p.end) < monthIndex(p.start)) return 'The end is before the start.';
  return null;
}

/** A month range as indices (inclusive), see monthIndex. */
export type Range = readonly [start: number, end: number];

/** The months a valid period covers, clipped to the current month; null if invalid. */
export function rangeOf(p: Period, today = new Date()): Range | null {
  if (periodProblem(p, today) !== null) return null;
  const now = monthIndex(currentMonth(today));
  const range = [monthIndex(p.start), p.end === null ? now : Math.min(monthIndex(p.end), now)] as const;
  return range[0] <= range[1] ? range : null;
}

/**
 * The periods as the server counts them (profile_edit.years_from_periods):
 * overlapping or back-to-back periods merged so parallel jobs count once,
 * nothing past the current month, both end months included. Invalid rows
 * are ignored, as on the server.
 */
export function mergedRanges(periods: Period[], today = new Date()): Range[] {
  const ranges = periods
    .map((p) => rangeOf(p, today))
    .filter((r): r is Range => r !== null)
    .sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  const merged: [number, number][] = [];
  for (const [s, e] of ranges) {
    const last = merged.at(-1);
    if (last && s <= last[1] + 1) last[1] = Math.max(last[1], e);
    else merged.push([s, e]);
  }
  return merged;
}

export function monthsIn(ranges: readonly Range[]): number {
  return ranges.reduce((sum, [s, e]) => sum + e - s + 1, 0);
}

/** Years of experience, exactly as the server computes them; null when unknown. */
export function yearsOf(periods: Period[], today = new Date()): number | null {
  const merged = mergedRanges(periods, today);
  return merged.length ? Math.round((monthsIn(merged) / 12) * 10) / 10 : null;
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
export const MONTH_NAMES = MONTHS;

/** 'YYYY-MM' -> 'Mar 2021'. */
export function monthLabel(label: string): string {
  const [year, month] = label.split('-').map(Number);
  return `${MONTHS[month - 1]} ${year}`;
}

/** A number of months in words: '8 months', '1 year', '2 years 3 months'. */
export function durationLabel(months: number): string {
  const y = Math.floor(months / 12);
  const m = months % 12;
  const part = (n: number, unit: string) => `${n} ${unit}${n === 1 ? '' : 's'}`;
  if (!y) return part(m, 'month');
  return m ? `${part(y, 'year')} ${part(m, 'month')}` : part(y, 'year');
}

// ---------------------------------------------------------------- whole form

export interface FormProblems {
  title: string | null;
  location: string | null;
  /** Per position: its title or company. */
  experiences: (string | null)[];
  /** Per position: its dates. */
  dates: (string | null)[];
  /** The profile would have nothing to embed: the API answers 422. */
  empty: string | null;
}

/**
 * Checks before saving. `hasCvText` is true when the CV had a summary or an
 * experience section: those verbatim texts are never edited and always feed
 * the vectors, so such a profile can never become empty.
 */
export function problemsOf(f: ProfileForm, hasCvText: boolean, today = new Date()): FormProblems {
  const tooLong = (v: string) => (squash(v).length > LIMITS.text ? `At most ${LIMITS.text} characters.` : null);
  return {
    title: tooLong(f.title),
    location: tooLong(f.location),
    experiences: f.experiences.map((e) =>
      !squash(e.title)
        ? e.start ? 'Add the job title these dates belong to, or remove the position.'
          : 'A job title is needed, or remove the position.'
        : tooLong(e.title) ?? tooLong(e.company ?? '')),
    dates: f.experiences.map((e) => datesProblem(e, today)),
    // backend/ml/fields.py builds the "full" text from the title, the skills
    // and the CV's own text; with none of them the API answers 422.
    empty: !hasCvText && !squash(f.title) && !f.skills.length
      ? 'Add at least a job title or a skill: we need something to match.'
      : null,
  };
}

export function hasProblems(p: FormProblems): boolean {
  return Boolean(p.title || p.location || p.empty
    || p.experiences.some(Boolean) || p.dates.some(Boolean));
}

const orNull = (v: string | null) => (v && squash(v)) || null;

/** The PUT body: the whole editable profile, without the form's row keys. */
export function toUpdate(f: ProfileForm): ProfileUpdate {
  return {
    title: orNull(f.title),
    location: orNull(f.location),
    skills: f.skills,
    experiences: f.experiences.map((e) => ({
      title: squash(e.title),
      company: orNull(e.company),
      start: e.start || null,
      end: e.start ? e.end : null,
    })),
    education: f.education.map(squash).filter(Boolean),
    languages: f.languages,
  };
}

/** True when the form differs from the saved profile (drives Save and the leave warning). */
export function isDirty(f: ProfileForm, saved: CandidateDetail): boolean {
  return JSON.stringify(toUpdate(f)) !== JSON.stringify(toUpdate(formOf(saved)));
}

/**
 * What each section changes in the matching (backend/ml/fields.py, rules.py
 * and recommend.py). Shown next to each section, so the candidate knows which
 * corrections matter for their matches and which only tidy the profile.
 */
export const USED_FOR: Record<keyof ProfileUpdate, string> = {
  title: 'Compared with offer titles',
  skills: 'Compared with the skills each offer asks for',
  experiences: 'The dates give your years of experience, checked against what offers ask for',
  education: 'Your highest degree is checked against the level offers ask for',
  languages: 'Offers that require a language you do not speak are hidden',
  location: 'Shown on your profile; choose cities with the filters on your matches',
};

/** Which parts of the profile an edit changes, to tell the candidate what to expect. */
export function changedParts(f: ProfileForm, saved: CandidateDetail): string[] {
  const a = toUpdate(f);
  const b = toUpdate(formOf(saved));
  const same = (x: unknown, y: unknown) => JSON.stringify(x) === JSON.stringify(y);
  const names = (u: ProfileUpdate) => u.experiences.map((e) => [e.title, e.company]);
  const dates = (u: ProfileUpdate) => u.experiences.map((e) => [e.start, e.end]);
  const parts: string[] = [];
  if (!same(a.title, b.title)) parts.push('job title');
  if (!same(a.skills, b.skills)) parts.push('skills');
  if (!same(names(a), names(b))) parts.push('positions');
  if (!same(dates(a), dates(b))) parts.push('years of experience');
  if (!same(a.education, b.education)) parts.push('education');
  if (!same(a.languages, b.languages)) parts.push('languages');
  if (!same(a.location, b.location)) parts.push('location');
  return parts;
}
