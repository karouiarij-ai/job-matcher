import { ChangeDetectionStrategy, Component, computed, input, signal } from '@angular/core';
import { MatIconModule } from '@angular/material/icon';
import { MatTooltipModule } from '@angular/material/tooltip';
import { TranslocoPipe } from '@jsverse/transloco';

import { RecommendationOut, SkillsMode } from '../../core/api/models';
import {
  SkillChip,
  baseOf,
  breakdownRows,
  coverageSentence,
  educationLine,
  experienceLine,
  matchedChips,
  missingChips,
  penaltyPoints,
  points,
} from './match-explain';

/** Chips shown before "+N more": enough for a real gap list, short enough to fit a phone. */
export const CHIP_LIMIT = 8;

/**
 * Why an offer was recommended, in full: the skills the candidate has and
 * lacks (nice-to-have ones outlined), the experience and education checks,
 * and how the score is made, field by field. The front card shows a summary
 * of it; this is the first section of the details panel.
 */
@Component({
  selector: 'km-match-why',
  imports: [MatIconModule, MatTooltipModule, TranslocoPipe],
  templateUrl: './match-why.html',
  styleUrl: './match-why.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class MatchWhy {
  readonly rec = input.required<RecommendationOut>();
  readonly skillsMode = input<SkillsMode | null>(null);

  protected readonly allMatched = signal(false);
  protected readonly allMissing = signal(false);

  protected readonly matched = computed(() => {
    const s = this.rec().skills;
    return s ? matchedChips(s) : [];
  });
  protected readonly missing = computed(() => {
    const s = this.rec().skills;
    return s ? missingChips(s) : [];
  });
  protected readonly shownMatched = computed(() => limit(this.matched(), this.allMatched()));
  protected readonly shownMissing = computed(() => limit(this.missing(), this.allMissing()));
  protected readonly hasNice = computed(() => [...this.matched(), ...this.missing()].some((c) => c.nice));
  protected readonly coverage = computed(() => {
    const s = this.rec().skills;
    return s ? coverageSentence(s) : null;
  });

  protected readonly experience = computed(() => {
    const r = this.rec().requirements?.experience;
    return r ? experienceLine(r) : null;
  });
  protected readonly education = computed(() => {
    const r = this.rec().requirements?.education;
    return r ? educationLine(r) : null;
  });

  protected readonly rows = computed(() => breakdownRows(this.rec(), this.skillsMode()));
  protected readonly before = computed(() => points(baseOf(this.rec())));
  protected readonly removed = computed(() => penaltyPoints(this.rec()));
  protected readonly total = computed(() => points(this.rec().score));
}

function limit(chips: SkillChip[], all: boolean): SkillChip[] {
  return all || chips.length <= CHIP_LIMIT ? chips : chips.slice(0, CHIP_LIMIT);
}
