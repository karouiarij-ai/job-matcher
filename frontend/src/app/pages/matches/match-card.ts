import { ChangeDetectionStrategy, Component, computed, input, output } from '@angular/core';
import { MatIconModule } from '@angular/material/icon';
import { TranslocoPipe } from '@jsverse/transloco';

import { RecommendationOut, SkillsMode } from '../../core/api/models';
import { t } from '../../core/i18n/language';
import {
  breakdownRows,
  coverageSentence,
  educationLine,
  experienceLine,
  matchedChips,
  missingChips,
  penaltyPoints,
} from './match-explain';
import { glanceChips, languageName, workModeLabel } from './offer-facts';
import { PanelSection } from './offer-panel';
import { ScoreRing } from './score-ring';

/** Chips rendered in each summary row; the row shows those that fit on one line. */
export const SUMMARY_CHIPS = 8;

/**
 * One recommendation as a card to swipe: the score ring, the offer and the
 * few facts that change a decision at a glance (salary, a near closing date,
 * a recent posting, a language the CV does not show), then the explanation
 * in short: how many required skills the CV covers, the first skills it has
 * and lacks, and any requirement it misses.
 *
 * The card never scrolls inside (a scroll area inside a card that is dragged
 * sideways is hard to use on a phone). The full explanation (every skill,
 * the requirements, how the score is made) opens with "Why this score", the
 * rest of the offer with "More details": both in the details panel, which
 * the deck opens. Presentational only: the deck owns gestures and reactions.
 */
@Component({
  selector: 'km-match-card',
  imports: [MatIconModule, ScoreRing, TranslocoPipe],
  templateUrl: './match-card.html',
  styleUrl: './match-card.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class MatchCard {
  readonly rec = input.required<RecommendationOut>();
  /** 1-based position in the candidate's ranking. */
  readonly rank = input.required<number>();
  /** How the skills field was scored, for the breakdown labels. */
  readonly skillsMode = input<SkillsMode | null>(null);
  /** The candidate followed the link to the original offer. */
  readonly opened = output<void>();
  /** The candidate asked for the details panel, opened at the explanation or at the offer. */
  readonly moreDetails = output<PanelSection>();

  /** Read once: a card is on screen for minutes, not days. */
  private readonly today = new Date();

  protected readonly languageName = computed(() => {
    const code = this.rec().language;
    return code ? languageName(code) : null;
  });
  protected readonly workMode = computed(() => workModeLabel(this.rec().details?.work_mode));
  protected readonly glance = computed(() => glanceChips(this.rec().details, this.today));

  protected readonly matched = computed(() => {
    const s = this.rec().skills;
    return s ? matchedChips(s).slice(0, SUMMARY_CHIPS) : [];
  });
  protected readonly missing = computed(() => {
    const s = this.rec().skills;
    return s ? missingChips(s).slice(0, SUMMARY_CHIPS) : [];
  });
  /** Required skills only, as in the coverage sentence. */
  protected readonly total = computed(() => {
    const s = this.rec().skills;
    return s ? s.matched.length + s.missing.length : 0;
  });
  protected readonly have = computed(() => this.rec().skills?.matched.length ?? 0);
  protected readonly coverage = computed(() => {
    const s = this.rec().skills;
    return s ? coverageSentence(s) : null;
  });

  /** The score by field, shown on tall cards (desktop); the details panel explains each one. */
  protected readonly rows = computed(() => breakdownRows(this.rec(), this.skillsMode()));
  protected readonly removed = computed(() => penaltyPoints(this.rec()));

  /** The experience and education checks, unmet ones first: on a short card only those stay. */
  protected readonly flags = computed(() => {
    const req = this.rec().requirements;
    const lines: { kind: string; text: string; meets: boolean }[] = [];
    const exp = req?.experience ? experienceLine(req.experience) : null;
    if (exp) lines.push({ kind: t('explain.fields.description'), text: exp.text, meets: exp.state === 'meets' });
    const edu = req?.education ? educationLine(req.education) : null;
    if (edu) lines.push({ kind: t('card.education'), text: edu.text, meets: edu.state === 'meets' });
    return lines.sort((a, b) => Number(a.meets) - Number(b.meets));
  });
}
