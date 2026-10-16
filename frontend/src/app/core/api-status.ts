import { Injectable, inject } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { catchError, interval, map, of, startWith, switchMap } from 'rxjs';

import { CandidateApi } from './api/api';
import { Health } from './api/models';

export type ApiStatus =
  | { state: 'checking' }
  | { state: 'online'; health: Health }
  | { state: 'offline' };

const EVERY_MS = 30_000;

/** Is FastAPI reachable? Checked at startup, then every 30 seconds. */
@Injectable({ providedIn: 'root' })
export class ApiStatusService {
  private readonly api = inject(CandidateApi);

  readonly status = toSignal(
    interval(EVERY_MS).pipe(
      startWith(0),                 // check right away, not after the first 30 s
      switchMap(() =>
        this.api.health().pipe(
          map((health): ApiStatus => ({ state: 'online', health })),
          catchError(() => of<ApiStatus>({ state: 'offline' })),
        ),
      ),
      startWith<ApiStatus>({ state: 'checking' }),
    ),
    { requireSync: true },
  );
}
