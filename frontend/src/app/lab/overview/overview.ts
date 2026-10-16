import { HttpErrorResponse } from '@angular/common/http';
import { ChangeDetectionStrategy, Component, computed, inject } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { Router } from '@angular/router';
import { catchError, forkJoin, map, of, startWith } from 'rxjs';

import { AdminSession } from '../../core/admin-session';
import { AdminApi } from '../../core/api/admin-api';
import { AdminConfigOut, CandidateSummary } from '../../core/api/models';

type State =
  | { state: 'loading' }
  | { state: 'error'; message: string }
  | { state: 'ready'; config: AdminConfigOut; candidates: CandidateSummary[] };

/** Readable names of the model aliases of ml/embeddings.py. */
export const MODEL_LABEL: Record<string, string> = {
  main: 'Multilingual MiniLM',
  baseline: 'English MiniLM',
  mpnet: 'Multilingual mpnet',
  e5: 'Multilingual E5',
};

@Component({
  selector: 'km-lab-overview',
  templateUrl: './overview.html',
  styleUrl: './overview.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class LabOverview {
  private readonly api = inject(AdminApi);
  private readonly session = inject(AdminSession);
  private readonly router = inject(Router);
  protected readonly label = MODEL_LABEL;

  protected readonly data = toSignal(
    forkJoin({ config: this.api.config(), candidates: this.api.candidates() }).pipe(
      map((d): State => ({ state: 'ready', ...d })),
      catchError((err: HttpErrorResponse) => of(this.failure(err))),
      startWith<State>({ state: 'loading' }),
    ),
    { requireSync: true },
  );

  protected readonly counts = computed(() => {
    const d = this.data();
    if (d.state !== 'ready') return null;
    const of = (source: string) => d.candidates.filter((c) => c.source === source);
    const uploads = of('upload');
    return {
      testSet: of('test_set').length,
      uploads: uploads.length,
      ready: uploads.filter((c) => c.status === 'ready').length,
    };
  });

  protected readonly models = computed(() => {
    const d = this.data();
    if (d.state !== 'ready') return [];
    return Object.entries(d.config.models).map(([alias, name]) => ({
      alias,
      name,
      label: MODEL_LABEL[alias] ?? alias,
      embedded: d.config.embedded_models.includes(alias),
      isCandidateModel: d.config.candidate_config.model === alias,
    }));
  });

  private failure(err: HttpErrorResponse): State {
    if (err.status === 401) {
      // The token changed on the server since sign-in.
      this.session.close();
      this.router.navigateByUrl('/admin/sign-in');
    }
    return { state: 'error', message: err.status === 0
      ? 'The API does not answer. Start it with uvicorn app.main:app.'
      : `The API answered ${err.status}.` };
  }
}
