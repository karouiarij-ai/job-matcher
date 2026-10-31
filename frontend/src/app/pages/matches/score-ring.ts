import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';

import { RecommendationOut } from '../../core/api/models';
import { points, ringSegments } from './match-explain';
import { t } from '../../core/i18n/language';

const R = 42;
const C = 2 * Math.PI * R;
/** Gap between two arcs, as a length on the circle. */
const GAP = 1.2;

let nextId = 0;

/**
 * The match score as a ring whose arcs are its own explanation: one arc per
 * late-fusion field (skills, experience, job title), sized by its
 * contribution, then a hatched arc for what the requirement penalties
 * removed. The number in the middle is the score out of 100.
 *
 * Arcs are dashes of one circle (stroke-dasharray), so each arc is a single
 * SVG element and draws in with a CSS animation of its dash offset.
 */
@Component({
  selector: 'km-score-ring',
  template: `
    <svg viewBox="0 0 100 100" role="img" [attr.aria-label]="label()">
      <defs>
        <pattern [attr.id]="hatchId" width="3" height="3" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
          <rect width="3" height="3" class="hatch-bg" />
          <line x1="0" y1="0" x2="0" y2="3" class="hatch-line" />
        </pattern>
      </defs>
      <circle class="track" cx="50" cy="50" [attr.r]="r" />
      @for (a of arcs(); track a.kind) {
        <circle cx="50" cy="50" [attr.r]="r" [attr.class]="'arc arc--' + a.kind"
                [attr.stroke]="a.kind === 'penalty' ? 'url(#' + hatchId + ')' : null"
                [style.stroke-dasharray]="a.dash" [style.stroke-dashoffset]="a.offset"
                [style.--from]="a.start" />
      }
    </svg>
    <span class="value" aria-hidden="true">
      <span class="num">{{ value() }}</span>
      <span class="unit">/ 100</span>
    </span>
  `,
  styles: `
    :host { position: relative; display: inline-grid; place-items: center; width: var(--ring-size, 112px); aspect-ratio: 1; }
    svg { width: 100%; height: 100%; transform: rotate(-90deg); overflow: visible; }
    circle { fill: none; stroke-width: 9; }
    .track { stroke: var(--mat-sys-surface-container-highest); }
    .arc { stroke-linecap: butt; animation: draw 700ms cubic-bezier(.2, .7, .2, 1) both; }
    .arc--skills, .arc--overall { stroke: var(--mat-sys-primary); }
    .arc--description { stroke: var(--mat-sys-tertiary); }
    .arc--title { stroke: color-mix(in srgb, var(--mat-sys-primary) 42%, var(--mat-sys-surface)); }
    .hatch-bg { fill: var(--km-missing-soft); }
    .hatch-line { stroke: var(--km-missing); stroke-width: 1.6; }
    @keyframes draw { from { stroke-dashoffset: var(--from); } }
    .value { position: absolute; display: grid; justify-items: center; line-height: 1; }
    .num {
      font-family: var(--km-display); font-weight: 700; letter-spacing: -0.03em;
      font-size: calc(var(--ring-size, 112px) * 0.34); font-variant-numeric: tabular-nums;
    }
    .unit { font-size: 12px; font-weight: 600; color: var(--mat-sys-on-surface-variant); margin-top: 2px; }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class ScoreRing {
  readonly rec = input.required<RecommendationOut>();

  protected readonly r = R;
  protected readonly hatchId = `km-hatch-${nextId++}`;

  protected readonly value = computed(() => points(this.rec().score));
  protected readonly label = computed(() => t('card.scoreLabel', { value: this.value() }));

  /**
   * One dash per arc. A dash of length L starting at fraction f of the
   * circle: dasharray "L C" and dashoffset -f*C. The animation starts each
   * dash collapsed at its own start (offset -f*C + L), so arcs grow in place.
   */
  protected readonly arcs = computed(() =>
    ringSegments(this.rec()).map((s) => {
      const len = Math.max(0, (s.to - s.from) * C - GAP);
      return {
        kind: s.kind,
        dash: `${len} ${C}`,
        offset: `${-s.from * C}`,
        start: `${-s.from * C + len}`,
      };
    }),
  );
}
