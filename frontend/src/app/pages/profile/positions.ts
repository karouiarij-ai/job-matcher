import { ChangeDetectionStrategy, Component, computed, input, model, signal } from '@angular/core';
import { MatButtonModule } from '@angular/material/button';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatIconModule } from '@angular/material/icon';
import { MatInputModule } from '@angular/material/input';
import { MatSlideToggleModule } from '@angular/material/slide-toggle';
import { TranslocoPipe } from '@jsverse/transloco';

import { t } from '../../core/i18n/language';

import { MonthPicker } from './month-picker';
import {
  ExperienceRow,
  LIMITS,
  Range,
  currentMonth,
  durationLabel,
  emptyExperience,
  mergedRanges,
  monthIndex,
  monthLabel,
  monthsIn,
  periodOfRow,
  periodsOf,
  rangeOf,
} from './profile-form';

/**
 * The candidate's positions, each with its own dates.
 *
 * A position is a job title, a company and an optional date range picked
 * with two month pickers. The years of experience are computed from all the
 * dated positions with the server's rule; the timeline above draws each
 * position's range and, on the last lane, what is actually counted after
 * overlapping jobs are merged and gaps left out.
 *
 * Dates the server found in the CV but could not attach to a job arrive as
 * positions without a title: the candidate names them or removes them.
 */
@Component({
  selector: 'km-positions',
  imports: [
    MatButtonModule,
    MatFormFieldModule,
    MatIconModule,
    MatInputModule,
    MatSlideToggleModule,
    MonthPicker,
    TranslocoPipe,
  ],
  templateUrl: './positions.html',
  styleUrl: './positions.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class Positions {
  readonly positions = model.required<ExperienceRow[]>();
  /** Per position: problem with its title or company, shown once a save was tried. */
  readonly nameProblems = input<(string | null)[]>([]);
  /** Per position: problem with its dates. */
  readonly dateProblems = input<(string | null)[]>([]);
  readonly showProblems = input(false);

  protected readonly limits = LIMITS;
  protected readonly thisMonth = currentMonth();
  protected readonly monthLabel = monthLabel;
  /** The position whose dates are being edited (its key), or null. */
  protected readonly open = signal<number | null>(null);
  /** The position hovered in the list or on the timeline, to light up the other. */
  protected readonly hover = signal<number | null>(null);

  protected readonly rows = computed(() =>
    this.positions().map((p) => {
      const period = periodOfRow(p);
      const range = period ? rangeOf(period) : null;
      return {
        row: p,
        range,
        name: p.title.trim() || t('positions.untitledName'),
        duration: range ? durationLabel(range[1] - range[0] + 1) : null,
        dates: p.start
          ? `${monthLabel(p.start)} – ${p.end === null ? t('positions.presentLower') : p.end ? monthLabel(p.end) : '…'}`
          : null,
      };
    }),
  );

  protected readonly merged = computed(() => mergedRanges(periodsOf(this.positions())));
  protected readonly counted = computed(() => durationLabel(monthsIn(this.merged())));
  /** Months that overlap and count once: shown so the merge is not a mystery. */
  protected readonly overlap = computed(() => {
    const sum = this.rows().reduce((n, r) => n + (r.range ? r.range[1] - r.range[0] + 1 : 0), 0);
    return sum - monthsIn(this.merged());
  });

  /** The timeline's scale: from January of the first year to the current month. */
  protected readonly axis = computed(() => {
    const merged = this.merged();
    if (!merged.length) return null;
    const firstYear = Math.floor(merged[0][0] / 12);
    const lo = firstYear * 12;
    const hi = monthIndex(this.thisMonth) + 1;
    const span = hi - lo;
    const years = Math.floor((hi - 1) / 12) - firstYear + 1;
    const every = years > 16 ? 5 : years > 8 ? 2 : 1;
    const ticks = [];
    for (let y = firstYear; y * 12 < hi; y++) {
      if ((y - firstYear) % every === 0) ticks.push({ year: y, left: ((y * 12 - lo) / span) * 100 });
    }
    return { lo, span, ticks };
  });

  protected bar(range: Range): { left: number; width: number } {
    const a = this.axis()!;
    return {
      left: ((range[0] - a.lo) / a.span) * 100,
      width: ((range[1] - range[0] + 1) / a.span) * 100,
    };
  }

  // ---------------------------------------------------------------- edits

  protected setName(row: ExperienceRow, change: Partial<Pick<ExperienceRow, 'title' | 'company'>>): void {
    this.update(row, change);
  }

  protected toggle(row: ExperienceRow): void {
    this.open.update((k) => (k === row.key ? null : row.key));
  }

  protected setStart(row: ExperienceRow, start: string): void {
    // A start after the end leaves the end to choose again, rather than
    // silently moving it: the To picker then asks for it.
    const end = row.end && row.end < start ? '' : row.end;
    this.update(row, { start, end });
  }

  protected setEnd(row: ExperienceRow, end: string): void {
    this.update(row, { end });
  }

  protected setCurrent(row: ExperienceRow, current: boolean): void {
    this.update(row, { end: current ? null : '' });
  }

  protected clearDates(row: ExperienceRow): void {
    this.update(row, { start: '', end: '' });
    this.open.set(null);
  }

  protected add(): void {
    const row = emptyExperience();
    this.positions.update((list) => [...list, row]);
    this.open.set(row.key);
    // Start with the job title: the dates are right below it.
    queueMicrotask(() => document.getElementById(`pos-title-${row.key}`)?.focus());
  }

  protected remove(row: ExperienceRow): void {
    this.positions.update((list) => list.filter((p) => p.key !== row.key));
    if (this.open() === row.key) this.open.set(null);
  }

  private update(row: ExperienceRow, change: Partial<ExperienceRow>): void {
    this.positions.update((list) => list.map((p) => (p.key === row.key ? { ...p, ...change } : p)));
  }
}
