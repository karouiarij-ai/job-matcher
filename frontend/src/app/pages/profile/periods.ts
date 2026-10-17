import { ChangeDetectionStrategy, Component, computed, input, model, signal } from '@angular/core';
import { MatButtonModule } from '@angular/material/button';
import { MatIconModule } from '@angular/material/icon';
import { MatSlideToggleModule } from '@angular/material/slide-toggle';

import { MonthPicker } from './month-picker';
import {
  LIMITS,
  PeriodRow,
  Range,
  currentMonth,
  durationLabel,
  emptyPeriod,
  mergedRanges,
  monthIndex,
  monthLabel,
  monthsIn,
  rangeOf,
} from './profile-form';

/**
 * The candidate's work periods: a timeline on top, the editable list below.
 *
 * The timeline is the explanation of the years counter. Each period is a bar;
 * the last lane shows what is actually counted, after overlapping periods are
 * merged (a part-time job next to a full-time one counts once) and gaps are
 * left out. It is the same computation as the server's, drawn.
 *
 * One period is edited at a time: its row opens two month pickers side by
 * side, and the timeline highlights its bar.
 */
@Component({
  selector: 'km-periods',
  imports: [MatButtonModule, MatIconModule, MatSlideToggleModule, MonthPicker],
  templateUrl: './periods.html',
  styleUrl: './periods.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class Periods {
  readonly periods = model.required<PeriodRow[]>();
  /** One message (or null) per row, shown once the candidate tried to save. */
  readonly problems = input<(string | null)[]>([]);
  readonly showProblems = input(false);

  protected readonly max = LIMITS.periods;
  protected readonly thisMonth = currentMonth();
  protected readonly monthLabel = monthLabel;
  /** The row being edited (its key), or null. */
  protected readonly open = signal<number | null>(null);
  /** The row hovered in the list or on the timeline, to light up the other. */
  protected readonly hover = signal<number | null>(null);

  protected readonly rows = computed(() =>
    this.periods().map((p) => {
      const range = rangeOf(p);
      return {
        row: p,
        range,
        duration: range ? durationLabel(range[1] - range[0] + 1) : null,
        text: p.start
          ? `${monthLabel(p.start)} – ${p.end === null ? 'present' : p.end ? monthLabel(p.end) : '…'}`
          : 'New period',
      };
    }),
  );

  protected readonly merged = computed(() => mergedRanges(this.periods()));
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

  protected toggle(row: PeriodRow): void {
    this.open.update((k) => (k === row.key ? null : row.key));
  }

  protected setStart(row: PeriodRow, start: string): void {
    // A start after the end leaves the end to choose again, rather than
    // silently moving it: the To picker then asks for it.
    const end = row.end && row.end < start ? '' : row.end;
    this.update(row, { start, end });
  }

  protected setEnd(row: PeriodRow, end: string): void {
    this.update(row, { end });
  }

  protected setCurrent(row: PeriodRow, current: boolean): void {
    this.update(row, { end: current ? null : '' });
  }

  protected add(): void {
    const row = emptyPeriod();
    this.periods.update((list) => [...list, row]);
    this.open.set(row.key);
  }

  protected remove(row: PeriodRow): void {
    this.periods.update((list) => list.filter((p) => p.key !== row.key));
    if (this.open() === row.key) this.open.set(null);
  }

  private update(row: PeriodRow, change: Partial<PeriodRow>): void {
    this.periods.update((list) => list.map((p) => (p.key === row.key ? { ...p, ...change } : p)));
  }
}
