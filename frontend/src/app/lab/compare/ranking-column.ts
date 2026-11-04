import {
  ChangeDetectionStrategy,
  Component,
  computed,
  input,
  model,
  output,
  signal,
} from '@angular/core';
import { MatButtonToggleModule } from '@angular/material/button-toggle';
import { MatIconModule } from '@angular/material/icon';
import { MatSelectModule } from '@angular/material/select';
import { MatSlideToggleModule } from '@angular/material/slide-toggle';
import { MatTooltipModule } from '@angular/material/tooltip';
import { TranslocoPipe } from '@jsverse/transloco';

import {
  Fusion,
  LabRecommendationsOut,
  RecommendationOut,
  SkillsMode,
} from '../../core/api/models';
import { t } from '../../core/i18n/language';
import { points } from '../../pages/matches/match-explain';
import { LABEL_TEXT, LabConfig, Move, moves } from './lab-compare';

export interface ModelOption {
  alias: string;
  label: string;
  embedded: boolean;
}

export type ColumnState =
  | { state: 'idle' }
  | { state: 'loading' }
  | { state: 'error'; message: string }
  | { state: 'ready'; result: LabRecommendationsOut };

/** Field names (translation keys), as on the candidate's match card. */
const FIELD_LABEL: Record<string, string> = {
  skills: 'explain.fields.skills',
  description: 'explain.fields.description',
  title: 'explain.fields.title',
};

/**
 * One side of the comparison: its configuration, then its ranking.
 *
 * Offers the other side also ranks are tinted, with how far they moved;
 * pointing at one (mouse or keyboard focus) lights up its twin across the
 * page, through the shared `linked` signal. The ground-truth label of each
 * judged offer sits on the right, so a reader sees at a glance which
 * configuration put the relevant offers first.
 */
@Component({
  selector: 'km-ranking-column',
  imports: [
    MatButtonToggleModule,
    MatIconModule,
    MatSelectModule,
    MatSlideToggleModule,
    MatTooltipModule,
    TranslocoPipe,
  ],
  templateUrl: './ranking-column.html',
  styleUrl: './ranking-column.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
  host: { '[attr.data-side]': 'side()' },
})
export class RankingColumn {
  readonly side = input.required<'A' | 'B'>();
  readonly config = input.required<LabConfig>();
  readonly models = input.required<ModelOption[]>();
  readonly column = input.required<ColumnState>();
  /** Offer ids of the other side, best first; empty while it loads. */
  readonly otherIds = input<number[]>([]);
  readonly showLabels = input(false);
  /** The offer pointed at on either side. */
  readonly linked = model<number | null>(null);
  readonly configChange = output<LabConfig>();

  protected readonly labelText = LABEL_TEXT;
  protected readonly fieldLabel = FIELD_LABEL;
  protected readonly points = points;
  protected readonly open = signal<number | null>(null);
  protected readonly skeleton = Array.from({ length: 6 }, (_, i) => i);

  protected readonly items = computed<RecommendationOut[]>(() => {
    const c = this.column();
    return c.state === 'ready' ? c.result.items : [];
  });

  protected readonly moves = computed<Map<number, Move>>(() =>
    moves(
      this.items().map((r) => r.offer_id),
      this.otherIds(),
    ),
  );

  protected readonly labels = computed<Record<string, number>>(() => {
    const c = this.column();
    return c.state === 'ready' ? c.result.labels : {};
  });

  protected readonly modelLabel = computed(
    () => this.models().find((m) => m.alias === this.config().model)?.label ?? this.config().model,
  );

  protected set(patch: Partial<LabConfig>): void {
    this.configChange.emit({ ...this.config(), ...patch });
  }

  protected setFusion(fusion: Fusion): void {
    this.set(fusion === 'hybrid' ? { fusion, skills: 'cosine', rules: true } : { fusion });
  }

  protected setSkills(skills: SkillsMode): void {
    this.set({ skills });
  }

  protected toggle(id: number): void {
    this.open.update((o) => (o === id ? null : id));
  }

  protected meta(r: RecommendationOut): string {
    return (
      [r.company, r.city, r.contract_type].filter((v) => !!v).join(', ') ||
      t('lab.column.noMeta')
    );
  }

  protected label(id: number): number | null {
    return this.labels()[String(id)] ?? null;
  }

  /** Short text of a move, shown as a badge: "↑ 3", "↓ 2", "Same rank" or "Only here". */
  protected badge(
    m: Move | undefined,
  ): { text: string; kind: 'up' | 'down' | 'same' | 'only' } | null {
    if (!m || this.otherIds().length === 0) return null;
    if (m.delta === null) return { text: t('lab.column.onlyHere'), kind: 'only' };
    if (m.delta === 0) return { text: t('lab.column.sameRank'), kind: 'same' };
    return m.delta > 0
      ? { text: `↑ ${m.delta}`, kind: 'up' }
      : { text: `↓ ${-m.delta}`, kind: 'down' };
  }

  protected badgeTip(m: Move | undefined): string {
    const other = this.side() === 'A' ? 'B' : 'A';
    if (!m || m.otherRank === null)
      return t('lab.column.notInTop', { side: other, n: this.otherIds().length });
    return t('lab.column.rankIn', { rank: m.otherRank, side: other });
  }
}
