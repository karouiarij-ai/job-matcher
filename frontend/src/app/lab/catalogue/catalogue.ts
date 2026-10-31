import { HttpErrorResponse } from '@angular/common/http';
import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { toObservable, toSignal } from '@angular/core/rxjs-interop';
import { MatButtonModule } from '@angular/material/button';
import { MatIconModule } from '@angular/material/icon';
import { MatTooltipModule } from '@angular/material/tooltip';
import { TranslocoPipe } from '@jsverse/transloco';
import { catchError, map, of, startWith, switchMap } from 'rxjs';

import { AdminApi } from '../../core/api/admin-api';
import { RefreshRunOut, RefreshRunsOut, RefreshStatus, RefreshStepOut } from '../../core/api/models';
import { formatDate, formatNumber, t } from '../../core/i18n/language';
import { labError, modelLabel } from '../lab-text';

type State =
  | { state: 'loading' }
  | { state: 'error'; message: string }
  | { state: 'ready'; data: RefreshRunsOut };

/** Steps of scripts/refresh_offers.py with a name in the translation files (lab.catalogue.steps.<name>). */
const STEPS = ['scrape', 'expire', 'clean', 'load', 'skills', 'load_skills'];

/**
 * The daily refresh of the job catalogue (scripts/refresh_offers.py, run by
 * scripts/scheduler.py): when it ran, what each step did, and whether the
 * offers candidates see are up to date.
 *
 * A run is "partial" when a step failed but the steps that did not depend
 * on it went through; the offers it could not finish stay hidden from
 * candidates until a later run embeds them, which the "open offers" figure
 * shows (embedded / open).
 */
@Component({
  selector: 'km-lab-catalogue',
  imports: [MatButtonModule, MatIconModule, MatTooltipModule, TranslocoPipe],
  templateUrl: './catalogue.html',
  styleUrl: './catalogue.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class LabCatalogue {
  private readonly api = inject(AdminApi);

  private readonly reload = signal(0);

  protected readonly view = toSignal(
    toObservable(this.reload).pipe(
      switchMap(() =>
        this.api.refreshRuns().pipe(
          map((data): State => ({ state: 'ready', data })),
          catchError((err: HttpErrorResponse) =>
            of<State>({ state: 'error', message: this.message(err) }),
          ),
          startWith<State>({ state: 'loading' }),
        ),
      ),
    ),
    { initialValue: { state: 'loading' } as State },
  );

  protected refresh(): void {
    this.reload.update((n) => n + 1);
  }

  protected statusLabel(s: RefreshStatus): string {
    return t(`lab.catalogue.status.${s}`);
  }

  protected stepLabel(step: RefreshStepOut): string {
    if (step.name.startsWith('embed:')) {
      const alias = step.name.slice('embed:'.length);
      return t('lab.catalogue.steps.embed', { model: modelLabel(alias) });
    }
    return STEPS.includes(step.name) ? t(`lab.catalogue.steps.${step.name}`) : step.name;
  }

  protected stepTooltip(step: RefreshStepOut): string {
    const what = t(`lab.catalogue.stepStatus.${step.status}`);
    const time = step.seconds !== null && step.status !== 'skipped'
      ? ` ${t('lab.catalogue.in', { duration: this.duration(step.seconds) })}` : '';
    return `${this.stepLabel(step)}${t('lab.catalogue.colon')}${what}${time}`;
  }

  protected modelNames(models: string[]): string {
    return models.map(modelLabel).join(', ');
  }

  protected time(hour: number, minute: number): string {
    return `${String(hour).padStart(2, '0')}:${String(minute).padStart(2, '0')}`;
  }

  /** "22 Oct, 18:03" (year added when it is not this year). */
  protected when(iso: string): string {
    const d = new Date(iso);
    const sameYear = d.getFullYear() === new Date().getFullYear();
    return formatDate(d, {
      day: 'numeric',
      month: 'short',
      ...(sameYear ? {} : { year: 'numeric' }),
      hour: '2-digit',
      minute: '2-digit',
    });
  }

  /** "3 h ago", "yesterday"…, for the last successful run. */
  protected ago(iso: string): string {
    const minutes = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
    if (minutes < 1) return t('lab.catalogue.ago.now');
    if (minutes < 60) return t('lab.catalogue.ago.minutes', { n: minutes });
    const hours = Math.round(minutes / 60);
    if (hours < 24) return t('lab.catalogue.ago.hours', { n: hours });
    const days = Math.round(hours / 24);
    return days === 1 ? t('lab.catalogue.ago.yesterday') : t('offers.relative.daysAgo', { count: days });
  }

  protected duration(seconds: number | null): string {
    if (seconds === null) return '–';
    if (seconds < 60) return `${Math.round(seconds)} s`;
    const minutes = Math.round(seconds / 60);
    if (minutes < 60) return `${minutes} min`;
    return `${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, '0')}`;
  }

  protected num(value: number | null): string {
    return value === null ? '–' : formatNumber(value);
  }

  protected pct(value: number): string {
    return `${formatNumber(value * 100, { maximumFractionDigits: value >= 0.995 && value < 1 ? 1 : 0, minimumFractionDigits: value >= 0.995 && value < 1 ? 1 : 0 })} %`;
  }

  /** Open offers not shown to candidates yet (not embedded with the main model). */
  protected hidden(run: RefreshRunOut): number {
    return run.open_offers !== null && run.open_embedded !== null ? run.open_offers - run.open_embedded : 0;
  }

  private message(err: HttpErrorResponse): string {
    // On a 401, sessionExpiredInterceptor already sends a signed-out person to sign in.
    return labError(err);
  }
}
