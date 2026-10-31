import { AfterViewInit, ChangeDetectionStrategy, Component, ElementRef, computed, inject } from '@angular/core';
import { MatButtonModule } from '@angular/material/button';
import { MAT_DIALOG_DATA, MatDialogModule, MatDialogRef } from '@angular/material/dialog';
import { MatIconModule } from '@angular/material/icon';
import { TranslocoPipe } from '@jsverse/transloco';

import { RecommendationOut, SkillsMode } from '../../core/api/models';
import { t } from '../../core/i18n/language';
import { points } from './match-explain';
import { MatchWhy } from './match-why';
import {
  closingLine,
  languageName,
  paragraphs,
  relativeDay,
  salaryLabel,
  shortDate,
  workModeLabel,
} from './offer-facts';

/** A reaction chosen from the panel; the deck applies it to the card. */
export type PanelReaction = 'like' | 'dismiss' | 'save';

/** Where the panel opens: at the explanation ("Why this score") or at the offer ("More details"). */
export type PanelSection = 'why' | 'offer';

export interface OfferPanelData {
  rec: RecommendationOut;
  rank: number;
  /** How the skills field was scored, for the score breakdown. */
  skillsMode?: SkillsMode | null;
  /** Defaults to the top of the panel, the explanation. */
  section?: PanelSection;
  /** The candidate followed the link to the original offer (recorded as an "open"). */
  onOpen: () => void;
}

interface FactRow {
  icon: string;
  label: string;
  value: string;
  /** Shown in the muted style: the employer did not give it. */
  missing?: boolean;
  /** Shown in the warning color: a near closing date. */
  flag?: boolean;
}

/**
 * Everything behind the front card: first why the offer was recommended (the
 * full explanation: every skill, the requirements, how the score is made),
 * then the whole offer (every practical fact, the languages asked for against
 * the CV, and the full description). "Why this score" opens it at the top,
 * "More details" at the offer. A dialog on wide screens, a sheet from the
 * bottom on phones, like the filters.
 *
 * Pass, Save and Like are repeated at the bottom: a candidate who has just
 * read the offer has made up their mind, and closing the panel only to
 * swipe would be one step too many. The deck applies the reaction, so undo
 * and the counters behave as for a swipe.
 */
@Component({
  selector: 'km-offer-panel',
  imports: [MatButtonModule, MatDialogModule, MatIconModule, MatchWhy, TranslocoPipe],
  templateUrl: './offer-panel.html',
  styleUrl: './offer-panel.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class OfferPanel implements AfterViewInit {
  protected readonly data = inject<OfferPanelData>(MAT_DIALOG_DATA);
  private readonly host = inject<ElementRef<HTMLElement>>(ElementRef);
  private readonly ref = inject<MatDialogRef<OfferPanel, PanelReaction>>(MatDialogRef);
  private readonly today = new Date();

  protected readonly rec = this.data.rec;
  protected readonly score = points(this.rec.score);

  protected readonly facts = computed<FactRow[]>(() => {
    const r = this.rec;
    const d = r.details;
    const rows: FactRow[] = [];
    if (d?.sector) rows.push({ icon: 'category', label: t('panel.facts.sector'), value: d.sector });
    if (r.city) rows.push({ icon: 'location_on', label: t('panel.facts.city'), value: r.city });
    if (r.contract_type) rows.push({ icon: 'work', label: t('panel.facts.contract'), value: r.contract_type });
    const mode = workModeLabel(d?.work_mode);
    if (mode) rows.push({ icon: 'apartment', label: t('panel.facts.workMode'), value: mode });
    const salary = salaryLabel(d?.salary);
    rows.push(salary
      ? { icon: 'payments', label: t('panel.facts.salary'), value: salary }
      : { icon: 'payments', label: t('panel.facts.salary'), value: t('panel.notDisclosed'), missing: true });
    if (d?.published_at) {
      rows.push({ icon: 'calendar_today', label: t('panel.facts.posted'), value: withDate('posted', d.published_at, this.today) });
    }
    if (d?.closes_at) {
      const closing = closingLine(d.closes_at, this.today)!;
      rows.push({ icon: 'event_busy', label: t('panel.facts.closes'), value: withDate('closing', d.closes_at, this.today),
                  flag: closing.flag });
    }
    if (r.language) rows.push({ icon: 'translate', label: t('panel.facts.writtenIn'), value: languageName(r.language) });
    return rows;
  });

  protected readonly languages = computed(() =>
    (this.rec.details?.languages ?? []).map((n) => ({
      name: languageName(n.code),
      reads: n.candidate_reads,
      note: t(n.candidate_reads ? 'panel.inCv' : 'panel.notInCv'),
    })),
  );

  protected readonly hasUnread = computed(() => this.languages().some((l) => !l.reads));

  protected readonly paragraphs = computed(() => paragraphs(this.rec.details?.description));

  ngAfterViewInit(): void {
    if (this.data.section !== 'offer') return;
    // Scroll the content, not the page: the offer starts right under the explanation.
    const content = this.host.nativeElement.querySelector<HTMLElement>('.content');
    const offer = this.host.nativeElement.querySelector<HTMLElement>('#o-offer');
    if (content && offer) content.scrollTop = offer.offsetTop - content.offsetTop;
  }

  protected open(): void {
    this.data.onOpen();
  }

  protected react(reaction: PanelReaction): void {
    this.ref.close(reaction);
  }
}

/**
 * The value of the Posted and Closes rows: the label already says which
 * date it is, so the value is "3 days ago · 23 Oct", or just "3 Nov" when
 * the date is a week or more away.
 */
export function withDate(kind: 'posted' | 'closing', iso: string, today: Date): string {
  const date = shortDate(iso, today);
  const relative = relativeDay(kind, iso, today);
  return relative ? `${relative} · ${date}` : date;
}
