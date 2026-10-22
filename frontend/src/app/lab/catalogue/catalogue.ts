import { HttpErrorResponse } from '@angular/common/http';
import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { toObservable, toSignal } from '@angular/core/rxjs-interop';
import { MatButtonModule } from '@angular/material/button';
import { MatIconModule } from '@angular/material/icon';
import { MatTooltipModule } from '@angular/material/tooltip';
import { Router } from '@angular/router';
import { catchError, map, of, startWith, switchMap } from 'rxjs';

import { AdminSession } from '../../core/admin-session';
import { AdminApi } from '../../core/api/admin-api';
import { RefreshRunOut, RefreshRunsOut, RefreshStatus, RefreshStepOut } from '../../core/api/models';
import { MODEL_LABEL } from '../overview/overview';

type State =
  | { state: 'loading' }
  | { state: 'error'; message: string }
  | { state: 'ready'; data: RefreshRunsOut };

const STATUS_LABEL: Record<RefreshStatus, string> = {
  ok: 'Complete',
  partial: 'Partial',
  failed: 'Failed',
  running: 'Running',
};

const STEP_LABEL: Record<string, string> = {
  scrape: 'Scrape new offers',
  expire: 'Expire closed offers',
  clean: 'Clean and deduplicate',
  load: 'Load into the database',
  skills: 'Extract skills (LLM)',
  load_skills: 'Load the skills',
};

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
  imports: [MatButtonModule, MatIconModule, MatTooltipModule],
  templateUrl: './catalogue.html',
  styleUrl: './catalogue.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class LabCatalogue {
  private readonly api = inject(AdminApi);
  private readonly session = inject(AdminSession);
  private readonly router = inject(Router);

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
    return STATUS_LABEL[s];
  }

  protected stepLabel(step: RefreshStepOut): string {
    if (step.name.startsWith('embed:')) {
      const alias = step.name.slice('embed:'.length);
      return `Embed with ${MODEL_LABEL[alias] ?? alias}`;
    }
    return STEP_LABEL[step.name] ?? step.name;
  }

  protected stepTooltip(step: RefreshStepOut): string {
    const what = { ok: 'done', failed: 'failed', skipped: 'skipped: an earlier step failed' }[step.status];
    const time = step.seconds !== null && step.status !== 'skipped' ? ` in ${this.duration(step.seconds)}` : '';
    return `${this.stepLabel(step)}: ${what}${time}`;
  }

  protected modelNames(models: string[]): string {
    return models.map((m) => MODEL_LABEL[m] ?? m).join(', ');
  }

  protected time(hour: number, minute: number): string {
    return `${String(hour).padStart(2, '0')}:${String(minute).padStart(2, '0')}`;
  }

  /** "22 Oct, 18:03" (year added when it is not this year). */
  protected when(iso: string): string {
    const d = new Date(iso);
    const sameYear = d.getFullYear() === new Date().getFullYear();
    return d.toLocaleString('en-GB', {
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
    if (minutes < 1) return 'just now';
    if (minutes < 60) return `${minutes} min ago`;
    const hours = Math.round(minutes / 60);
    if (hours < 24) return `${hours} h ago`;
    const days = Math.round(hours / 24);
    return days === 1 ? 'yesterday' : `${days} days ago`;
  }

  protected duration(seconds: number | null): string {
    if (seconds === null) return '–';
    if (seconds < 60) return `${Math.round(seconds)} s`;
    const minutes = Math.round(seconds / 60);
    if (minutes < 60) return `${minutes} min`;
    return `${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, '0')}`;
  }

  protected num(value: number | null): string {
    return value === null ? '–' : value.toLocaleString('en-GB');
  }

  protected pct(value: number): string {
    return `${(value * 100).toFixed(value >= 0.995 && value < 1 ? 1 : 0)} %`;
  }

  /** Open offers not shown to candidates yet (not embedded with the main model). */
  protected hidden(run: RefreshRunOut): number {
    return run.open_offers !== null && run.open_embedded !== null ? run.open_offers - run.open_embedded : 0;
  }

  private message(err: HttpErrorResponse): string {
    if (err.status === 401) {
      this.session.close();
      this.router.navigateByUrl('/admin/sign-in');
      return 'The lab token is no longer valid.';
    }
    return err.status === 0
      ? 'The API does not answer. Start it with uvicorn app.main:app.'
      : `The API answered ${err.status}.`;
  }
}
