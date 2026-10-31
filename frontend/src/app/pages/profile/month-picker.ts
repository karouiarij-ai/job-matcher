import {
  ChangeDetectionStrategy,
  Component,
  ElementRef,
  computed,
  effect,
  inject,
  input,
  output,
  signal,
  untracked,
} from '@angular/core';
import { MatIconModule } from '@angular/material/icon';

import { t } from '../../core/i18n/language';
import { currentMonth, monthIndex, monthLabel, monthNames } from './profile-form';

/**
 * Pick a month in two taps: choose the year with the arrows, then the month.
 *
 * Replaces the browser's <input type="month">, which looks different in
 * every browser, opens a day calendar for a value that has no day, and has
 * no month picker at all in Firefox. CVs give months and years, so the
 * control offers exactly that.
 *
 * Months that cannot be chosen (in the future, or before the start for an
 * end date) are disabled, so an impossible period cannot be entered. The
 * whole period (rangeStart..rangeEnd) is tinted in both pickers so the
 * candidate sees the range being built.
 *
 * Keyboard: arrows move between months, Page Up / Page Down change the year,
 * Enter or Space picks.
 */
@Component({
  selector: 'km-month-picker',
  imports: [MatIconModule],
  template: `
    <div class="head">
      <span class="label" [id]="id + '-label'">{{ label() }}</span>
      <span class="value">{{ value() ? monthLabel(value()!) : (placeholder() ?? choose()) }}</span>
    </div>
    <div class="years">
      <button type="button" class="nav" (click)="shiftYear(-1)" [disabled]="year() <= minYear()"
              [attr.aria-label]="previousLabel()">
        <mat-icon>chevron_left</mat-icon>
      </button>
      <span class="year" aria-live="polite">{{ year() }}</span>
      <button type="button" class="nav" (click)="shiftYear(1)" [disabled]="year() >= maxYear()"
              [attr.aria-label]="nextLabel()">
        <mat-icon>chevron_right</mat-icon>
      </button>
    </div>
    <div class="grid" role="group" [attr.aria-labelledby]="id + '-label'" (keydown)="onKey($event)">
      @for (m of cells(); track m.month) {
        <button type="button" class="month" [attr.data-month]="m.month"
                [class.is-picked]="m.picked" [class.is-in]="m.inRange" [class.is-now]="m.now"
                [disabled]="m.disabled" [attr.aria-pressed]="m.picked"
                [attr.aria-label]="m.full" [tabindex]="m.month === focusMonth() ? 0 : -1"
                (click)="pick(m.month)">
          {{ m.short }}
        </button>
      }
    </div>
  `,
  styleUrl: './month-picker.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class MonthPicker {
  private static seq = 0;
  protected readonly id = `km-mp-${MonthPicker.seq++}`;
  private readonly host = inject<ElementRef<HTMLElement>>(ElementRef);

  /** 'YYYY-MM' or null. */
  readonly value = input<string | null>(null);
  readonly label = input.required<string>();
  /** Shown while no month is picked; by default "Choose a month" in the interface language. */
  readonly placeholder = input<string | null>(null);
  /** Earliest month allowed ('YYYY-MM'); for an end date, the start. */
  readonly min = input<string | null>(null);
  /** Latest month allowed; defaults to the current month. */
  readonly max = input<string>(currentMonth());
  /** The period being edited, to tint the months in between. */
  readonly rangeStart = input<string | null>(null);
  readonly rangeEnd = input<string | null>(null);
  /** Year shown when there is no value yet. */
  readonly startYear = input<number | null>(null);

  readonly picked = output<string>();

  protected readonly monthLabel = monthLabel;
  protected readonly year = signal(new Date().getFullYear());
  protected readonly focusMonth = signal(1);

  protected readonly minYear = computed(() => Number((this.min() ?? '1960-01').slice(0, 4)));
  protected readonly maxYear = computed(() => Number(this.max().slice(0, 4)));
  protected readonly choose = computed(() => t('positions.chooseMonth'));
  protected readonly previousLabel = computed(() => t('positions.previousYear', { year: this.year() - 1 }));
  protected readonly nextLabel = computed(() => t('positions.nextYear', { year: this.year() + 1 }));

  protected readonly cells = computed(() => {
    const year = this.year();
    const lo = this.min() ? monthIndex(this.min()!) : -Infinity;
    const hi = monthIndex(this.max());
    const now = monthIndex(currentMonth());
    const value = this.value() ? monthIndex(this.value()!) : null;
    const rs = this.rangeStart() ? monthIndex(this.rangeStart()!) : null;
    const re = this.rangeEnd() ? monthIndex(this.rangeEnd()!) : rs !== null ? now : null;
    return monthNames().map((short, i) => {
      const idx = year * 12 + i;
      return {
        month: i + 1,
        short,
        full: `${short} ${year}`,
        picked: idx === value,
        inRange: rs !== null && re !== null && idx >= rs && idx <= re,
        now: idx === now,
        disabled: idx < lo || idx > hi,
      };
    });
  });

  constructor() {
    // Follow the value (or the min, for a new end date) when it changes from outside.
    effect(() => {
      const v = this.value() ?? this.min();
      const fallback = this.startYear() ?? this.maxYear();
      untracked(() => {
        if (v) {
          this.year.set(Number(v.slice(0, 4)));
          this.focusMonth.set(Number(v.slice(5, 7)));
        } else {
          this.year.set(Math.min(fallback, this.maxYear()));
          this.focusMonth.set(this.firstEnabled());
        }
      });
    });
  }

  protected shiftYear(delta: number): void {
    this.year.update((y) => Math.min(this.maxYear(), Math.max(this.minYear(), y + delta)));
    if (this.cells()[this.focusMonth() - 1].disabled) this.focusMonth.set(this.firstEnabled());
  }

  protected pick(month: number): void {
    this.focusMonth.set(month);
    this.picked.emit(`${this.year()}-${String(month).padStart(2, '0')}`);
  }

  protected onKey(event: KeyboardEvent): void {
    const steps: Record<string, number> = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -3, ArrowDown: 3 };
    if (event.key === 'PageUp' || event.key === 'PageDown') {
      event.preventDefault();
      this.shiftYear(event.key === 'PageUp' ? -1 : 1);
      this.focusCell();
      return;
    }
    const step = steps[event.key];
    if (!step) return;
    event.preventDefault();
    let m = this.focusMonth();
    for (let i = 0; i < 12; i++) {
      m += step;
      if (m < 1 || m > 12) {
        // Crossing the year edge moves to the neighbouring year.
        const delta = m < 1 ? -1 : 1;
        const next = this.year() + delta;
        if (next < this.minYear() || next > this.maxYear()) return;
        this.year.set(next);
        m = m < 1 ? m + 12 : m - 12;
      }
      if (!this.cells()[m - 1].disabled) break;
    }
    this.focusMonth.set(m);
    this.focusCell();
  }

  private firstEnabled(): number {
    const cell = this.cells().find((c) => !c.disabled);
    return cell ? cell.month : 1;
  }

  private focusCell(): void {
    queueMicrotask(() =>
      this.host.nativeElement
        .querySelector<HTMLButtonElement>(`.month[data-month="${this.focusMonth()}"]`)
        ?.focus(),
    );
  }
}
