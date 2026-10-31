import { HttpErrorResponse } from '@angular/common/http';
import { ChangeDetectionStrategy, Component, computed, inject } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { TranslocoPipe } from '@jsverse/transloco';
import { catchError, forkJoin, map, of, startWith } from 'rxjs';

import { AdminApi } from '../../core/api/admin-api';
import { AdminConfigOut, CandidateSummary } from '../../core/api/models';
import { labError, modelLabel } from '../lab-text';

type State =
  | { state: 'loading' }
  | { state: 'error'; message: string }
  | { state: 'ready'; config: AdminConfigOut; candidates: CandidateSummary[] };

@Component({
  selector: 'km-lab-overview',
  imports: [TranslocoPipe],
  templateUrl: './overview.html',
  styleUrl: './overview.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class LabOverview {
  private readonly api = inject(AdminApi);
  protected readonly modelLabel = modelLabel;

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
      label: modelLabel(alias),
      embedded: d.config.embedded_models.includes(alias),
      isCandidateModel: d.config.candidate_config.model === alias,
    }));
  });

  private failure(err: HttpErrorResponse): State {
    return { state: 'error', message: labError(err) };
  }
}
