import { AfterViewInit, ChangeDetectionStrategy, Component, ElementRef, computed, inject } from '@angular/core';
import { MatButtonModule } from '@angular/material/button';
import { MAT_DIALOG_DATA, MatDialogModule, MatDialogRef } from '@angular/material/dialog';
import { MatIconModule } from '@angular/material/icon';

import { RecommendationOut, SkillsMode } from '../../core/api/models';
import { points } from './match-explain';
import { MatchWhy } from './match-why';
import {
  closingLine,
  languageName,
  paragraphs,
  postedLine,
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
  imports: [MatButtonModule, MatDialogModule, MatIconModule, MatchWhy],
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
    if (d?.sector) rows.push({ icon: 'category', label: 'Sector', value: d.sector });
    if (r.city) rows.push({ icon: 'location_on', label: 'City', value: r.city });
    if (r.contract_type) rows.push({ icon: 'work', label: 'Contract', value: r.contract_type });
    const mode = workModeLabel(d?.work_mode);
    if (mode) rows.push({ icon: 'apartment', label: 'Work mode', value: mode });
    const salary = salaryLabel(d?.salary);
    rows.push(salary
      ? { icon: 'payments', label: 'Salary', value: salary }
      : { icon: 'payments', label: 'Salary', value: 'Not disclosed', missing: true });
    if (d?.published_at) {
      const posted = postedLine(d.published_at, this.today)!;
      rows.push({ icon: 'calendar_today', label: 'Posted', value: withDate(posted.text, d.published_at, this.today) });
    }
    if (d?.closes_at) {
      const closing = closingLine(d.closes_at, this.today)!;
      rows.push({ icon: 'event_busy', label: 'Closes', value: withDate(closing.text, d.closes_at, this.today),
                  flag: closing.flag });
    }
    if (r.language) rows.push({ icon: 'translate', label: 'Written in', value: languageName(r.language) });
    return rows;
  });

  protected readonly languages = computed(() =>
    (this.rec.details?.languages ?? []).map((n) => ({
      name: languageName(n.code),
      reads: n.candidate_reads,
      note: n.candidate_reads ? 'In your CV' : 'Not in your CV',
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
 * date it is, so "Posted 3 days ago" becomes "3 days ago · 23 Oct", and
 * "Closes 3 Nov" just "3 Nov".
 */
export function withDate(text: string, iso: string, today: Date): string {
  const date = shortDate(iso, today);
  const rest = text.replace(/^(Posted|Closes)\s+/, '');
  const value = rest.charAt(0).toUpperCase() + rest.slice(1);
  return rest.includes(date) ? value : `${value} · ${date}`;
}
