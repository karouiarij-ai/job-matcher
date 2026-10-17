import { HttpErrorResponse } from '@angular/common/http';
import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  signal,
} from '@angular/core';
import { toObservable, toSignal } from '@angular/core/rxjs-interop';
import { MatButtonModule } from '@angular/material/button';
import { MatButtonToggleModule } from '@angular/material/button-toggle';
import { MatIconModule } from '@angular/material/icon';
import { MatSelectModule } from '@angular/material/select';
import { MatTooltipModule } from '@angular/material/tooltip';
import { ActivatedRoute, Router } from '@angular/router';
import {
  Observable,
  catchError,
  distinctUntilChanged,
  forkJoin,
  map,
  of,
  startWith,
  switchMap,
} from 'rxjs';

import { AdminSession } from '../../core/admin-session';
import { AdminApi } from '../../core/api/admin-api';
import { AdminConfigOut, CandidateSummary, LabCatalog } from '../../core/api/models';
import { MODEL_LABEL } from '../overview/overview';
import {
  LabConfig,
  PRESETS,
  Preset,
  decodeConfig,
  describe,
  encodeConfig,
  formatDelta,
  formatMetric,
  metricRows,
  presetOf,
  sameConfig,
  shared,
} from './lab-compare';
import { ColumnState, ModelOption, RankingColumn } from './ranking-column';

type Setup =
  | { state: 'loading' }
  | { state: 'error'; message: string }
  | { state: 'ready'; config: AdminConfigOut; candidates: CandidateSummary[] };

interface Query {
  id: number;
  config: LabConfig;
  catalog: LabCatalog;
}

/** Depth of each ranking: the cut-off of the main results table (P@10, NDCG@10). */
const K = 10;

/**
 * The admin lab's comparison: one CV, ranked by two configurations side by side.
 *
 * Everything the page shows is in its address (?cv=&a=&b=&catalog=), so a
 * comparison prepared before the defense opens again with one link, and the
 * browser's back button undoes a change of setting. Each side reloads on its
 * own: changing B does not rank A again.
 *
 * For a test-set CV, rankings default to the frozen catalogue the
 * annotators judged, so the metrics on screen are the evaluation's own.
 */
@Component({
  selector: 'km-lab-compare',
  imports: [
    MatButtonModule,
    MatButtonToggleModule,
    MatIconModule,
    MatSelectModule,
    MatTooltipModule,
    RankingColumn,
  ],
  templateUrl: './compare.html',
  styleUrl: './compare.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class LabCompare {
  private readonly api = inject(AdminApi);
  private readonly session = inject(AdminSession);
  private readonly router = inject(Router);
  private readonly route = inject(ActivatedRoute);

  protected readonly presets = PRESETS;
  protected readonly describe = describe;
  protected readonly formatMetric = formatMetric;
  protected readonly formatDelta = formatDelta;
  /** The offer pointed at, shared by both columns. */
  protected readonly linked = signal<number | null>(null);

  protected readonly setup = toSignal(
    forkJoin({ config: this.api.config(), candidates: this.api.candidates() }).pipe(
      map((d): Setup => ({ state: 'ready', ...d })),
      catchError((err: HttpErrorResponse) =>
        of<Setup>({ state: 'error', message: this.message(err) }),
      ),
      startWith<Setup>({ state: 'loading' }),
    ),
    { requireSync: true },
  );

  private readonly params = toSignal(this.route.queryParamMap, { requireSync: true });

  protected readonly models = computed<ModelOption[]>(() => {
    const s = this.setup();
    if (s.state !== 'ready') return [];
    return Object.keys(s.config.models).map((alias) => ({
      alias,
      label: MODEL_LABEL[alias] ?? alias,
      embedded: s.config.embedded_models.includes(alias),
    }));
  });

  /** CVs that can be ranked, test set first. */
  protected readonly groups = computed(() => {
    const s = this.setup();
    const ready = s.state === 'ready' ? s.candidates.filter((c) => c.status === 'ready') : [];
    return [
      { label: 'Test set, labeled', items: ready.filter((c) => c.source === 'test_set') },
      { label: 'Uploaded in the app', items: ready.filter((c) => c.source !== 'test_set') },
    ].filter((g) => g.items.length);
  });

  protected readonly candidate = computed(() => {
    const s = this.setup();
    const id = Number(this.params().get('cv'));
    return s.state === 'ready'
      ? (s.candidates.find((c) => c.id === id && c.status === 'ready') ?? null)
      : null;
  });

  /** The CV has labels on the server: the ground truth exists and covers it. */
  protected readonly judged = computed(() => {
    const s = this.setup();
    const c = this.candidate();
    return !!(s.state === 'ready' && c && s.config.ground_truth?.cvs.includes(c.cv_key));
  });

  protected readonly groundTruth = computed(() => {
    const s = this.setup();
    return s.state === 'ready' ? s.config.ground_truth : null;
  });

  protected readonly catalog = computed<LabCatalog>(() => {
    const frozenOk = this.judged() && this.groundTruth()?.catalog_max_id != null;
    return frozenOk && this.params().get('catalog') !== 'live' ? 'frozen' : 'live';
  });

  private readonly embedded = computed(() =>
    this.models()
      .filter((m) => m.embedded)
      .map((m) => m.alias),
  );

  protected readonly configA = computed(() =>
    decodeConfig(this.params().get('a'), this.embedded(), this.fallback('a')),
  );
  protected readonly configB = computed(() =>
    decodeConfig(this.params().get('b'), this.embedded(), this.fallback('b')),
  );
  protected readonly activePreset = computed(() => presetOf(this.configA(), this.configB()));
  protected readonly identical = computed(() => sameConfig(this.configA(), this.configB()));

  private readonly queryA = computed(() => this.query(this.configA()));
  private readonly queryB = computed(() => this.query(this.configB()));
  protected readonly columnA = this.column(this.queryA);
  protected readonly columnB = this.column(this.queryB);

  protected readonly idsA = computed(() => ids(this.columnA()));
  protected readonly idsB = computed(() => ids(this.columnB()));
  protected readonly overlap = computed(() =>
    this.idsA().length && this.idsB().length ? shared(this.idsA(), this.idsB()) : null,
  );

  protected readonly evaluationA = computed(() => evaluation(this.columnA()));
  protected readonly evaluationB = computed(() => evaluation(this.columnB()));
  protected readonly metrics = computed(() => metricRows(this.evaluationA(), this.evaluationB()));
  /** Ground truth known for the CV, but none of its judged offers is relevant. */
  protected readonly noRelevant = computed(() => {
    const e = this.evaluationA() ?? this.evaluationB();
    return !!e && e.metrics === null;
  });

  constructor() {
    // Open on the first test-set CV, so the lab shows a comparison at once.
    effect(() => {
      const first = this.groups()[0]?.items[0];
      if (first && !this.params().get('cv')) this.update({ cv: first.id }, true);
    });
  }

  protected pick(id: number): void {
    this.update({ cv: id });
  }

  protected setCatalog(catalog: LabCatalog): void {
    this.update({ catalog: catalog === 'frozen' ? null : 'live' });
  }

  protected setA(c: LabConfig): void {
    this.update({ a: encodeConfig(c) });
  }

  protected setB(c: LabConfig): void {
    this.update({ b: encodeConfig(c) });
  }

  protected apply(p: Preset): void {
    this.update({ a: encodeConfig(p.a), b: encodeConfig(p.b) });
  }

  protected swap(): void {
    this.update({ a: encodeConfig(this.configB()), b: encodeConfig(this.configA()) });
  }

  protected modelName(alias: string): string {
    return MODEL_LABEL[alias] ?? alias;
  }

  protected years(c: CandidateSummary): string {
    return c.years_of_experience === null
      ? 'years unknown'
      : `${c.years_of_experience.toFixed(1)} years`;
  }

  private update(params: Record<string, string | number | null>, replace = false): void {
    this.router.navigate([], {
      queryParams: params,
      queryParamsHandling: 'merge',
      replaceUrl: replace,
    });
  }

  /** Before any choice: the comparison the evaluation cares about most, early against late fusion. */
  private fallback(side: 'a' | 'b'): LabConfig {
    const preset = PRESETS[0];
    const base = side === 'a' ? preset.a : preset.b;
    const models = this.embedded();
    return models.includes(base.model) || !models.length ? base : { ...base, model: models[0] };
  }

  private query(config: LabConfig): Query | null {
    const c = this.candidate();
    return c ? { id: c.id, config, catalog: this.catalog() } : null;
  }

  private column(query: () => Query | null) {
    return toSignal(
      toObservable(computed(query)).pipe(
        distinctUntilChanged((x, y) => JSON.stringify(x) === JSON.stringify(y)),
        switchMap((q): Observable<ColumnState> => {
          if (!q) return of({ state: 'idle' });
          return this.api.recommendations(q.id, { ...q.config, catalog: q.catalog, k: K }).pipe(
            map((result): ColumnState => ({ state: 'ready', result })),
            catchError((err: HttpErrorResponse) =>
              of<ColumnState>({ state: 'error', message: this.message(err) }),
            ),
            startWith<ColumnState>({ state: 'loading' }),
          );
        }),
      ),
      { initialValue: { state: 'idle' } as ColumnState },
    );
  }

  private message(err: HttpErrorResponse): string {
    if (err.status === 401) {
      // The token changed on the server since sign-in.
      this.session.close();
      this.router.navigateByUrl('/admin/sign-in');
      return 'The lab token is no longer valid.';
    }
    if (err.status === 0) return 'The API does not answer. Start it with uvicorn app.main:app.';
    const detail = typeof err.error?.detail === 'string' ? err.error.detail : null;
    return detail ?? `The API answered ${err.status}.`;
  }
}

function ids(c: ColumnState): number[] {
  return c.state === 'ready' ? c.result.items.map((r) => r.offer_id) : [];
}

function evaluation(c: ColumnState) {
  return c.state === 'ready' ? c.result.evaluation : null;
}
