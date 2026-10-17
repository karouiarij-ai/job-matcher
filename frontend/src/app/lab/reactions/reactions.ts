import { HttpErrorResponse } from '@angular/common/http';
import { ChangeDetectionStrategy, Component, inject } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { MatTooltipModule } from '@angular/material/tooltip';
import { Router } from '@angular/router';
import { catchError, forkJoin, map, of, startWith } from 'rxjs';

import { AdminSession } from '../../core/admin-session';
import { AdminApi } from '../../core/api/admin-api';
import { RankConfigOut, RateOut, ReactionStatsOut, ReactionsOut } from '../../core/api/models';
import { describe, sameConfig } from '../compare/lab-compare';
import { MODEL_LABEL } from '../overview/overview';

type State =
  | { state: 'loading' }
  | { state: 'error'; message: string }
  | { state: 'ready'; reactions: ReactionsOut; current: RankConfigOut };

/**
 * The online signals of the evaluation: what candidates did with the cards
 * of their deck, per ranking configuration.
 *
 * Each reaction is logged with the configuration the card was ranked with
 * (backend/app/config.py, REC_* settings), so a configuration tried during a
 * round of test sessions gets its own row. Rates come with their 95 %
 * interval: with a handful of testers, two rates whose intervals overlap do
 * not show that one configuration is better.
 */
@Component({
  selector: 'km-lab-reactions',
  imports: [MatTooltipModule],
  templateUrl: './reactions.html',
  styleUrl: './reactions.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class LabReactions {
  private readonly api = inject(AdminApi);
  private readonly session = inject(AdminSession);
  private readonly router = inject(Router);

  protected readonly data = toSignal(
    forkJoin({ reactions: this.api.reactions(), config: this.api.config() }).pipe(
      map((d): State => ({
        state: 'ready',
        reactions: d.reactions,
        current: d.config.candidate_config,
      })),
      catchError((err: HttpErrorResponse) =>
        of<State>({ state: 'error', message: this.message(err) }),
      ),
      startWith<State>({ state: 'loading' }),
    ),
    { requireSync: true },
  );

  protected modelName(c: RankConfigOut): string {
    return MODEL_LABEL[c.model] ?? c.model;
  }

  protected describe(c: RankConfigOut): string {
    return describe(c);
  }

  protected isCurrent(row: ReactionStatsOut, current: RankConfigOut): boolean {
    return !!row.config && sameConfig(row.config, current);
  }

  protected pct(rate: RateOut | null): string {
    return rate ? `${Math.round(rate.value * 100)} %` : '–';
  }

  protected interval(rate: RateOut | null): string {
    return rate
      ? `95 % interval: ${Math.round(rate.low * 100)}–${Math.round(rate.high * 100)} %`
      : '';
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
