import { ChangeDetectionStrategy, Component, computed, input, output, signal } from '@angular/core';
import { MatIconModule } from '@angular/material/icon';
import { MatTooltipModule } from '@angular/material/tooltip';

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
import { glanceChips, languageName, workModeLabel } from './offer-facts';
import { ScoreRing } from './score-ring';

/** Chips shown before "+N more": enough for a real gap list, short enough to fit a phone. */
export const CHIP_LIMIT = 8;

/**
 * One explained recommendation: the score ring, the offer and the few facts
 * that change a decision at a glance (salary, a near closing date, a recent
 * posting, a language the CV does not show), then why it was recommended
 * (skills the candidate has and lacks, the requirements, and how the score
 * is made). The rest of the offer waits behind "More details", so the card
 * stays light to swipe. Presentational only: the deck owns the gestures,
 * the reactions and the details panel.
 */
@Component({
  selector: 'km-match-card',
  imports: [MatIconModule, MatTooltipModule, ScoreRing],
  templateUrl: './match-card.html',
  styleUrl: './match-card.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class MatchCard {
  readonly rec = input.required<RecommendationOut>();
  /** 1-based position in the candidate's ranking. */
  readonly rank = input.required<number>();
  readonly skillsMode = input<SkillsMode | null>(null);
  /** The candidate followed the link to the original offer. */
  readonly opened = output<void>();
  /** The candidate asked for the whole offer. */
  readonly moreDetails = output<void>();

  /** Read once: a card is on screen for minutes, not days. */
  private readonly today = new Date();

  protected readonly allMatched = signal(false);
  protected readonly allMissing = signal(false);

  protected readonly languageName = computed(() => {
    const code = this.rec().language;
    return code ? languageName(code) : null;
  });
  protected readonly workMode = computed(() => workModeLabel(this.rec().details?.work_mode));
  protected readonly glance = computed(() => glanceChips(this.rec().details, this.today));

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
