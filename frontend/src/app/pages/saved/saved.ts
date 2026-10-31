import { NgTemplateOutlet } from '@angular/common';
import { HttpErrorResponse } from '@angular/common/http';
import { ChangeDetectionStrategy, Component, DestroyRef, OnInit, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { MatButtonModule } from '@angular/material/button';
import { MatIconModule } from '@angular/material/icon';
import { MatSnackBar, MatSnackBarModule } from '@angular/material/snack-bar';
import { MatTooltipModule } from '@angular/material/tooltip';
import { RouterLink } from '@angular/router';
import { TranslocoPipe } from '@jsverse/transloco';
import { forkJoin } from 'rxjs';

import { CandidateApi } from '../../core/api/api';
import { FeedbackAction } from '../../core/api/models';
import { CandidateSession } from '../../core/candidate-session';
import { formatDate, t } from '../../core/i18n/language';
import { problemText } from '../../core/ui/problems';
import { StateMessage } from '../../core/ui/state';

/** One row of the page: a saved or a liked offer. */
export interface KeptOffer {
  offer_id: number;
  title: string;
  company: string | null;
  city: string | null;
  contract_type: string | null;
  url: string | null;
  is_active: boolean;
  /** When it was saved or liked. */
  at: string;
}

type Load =
  | { kind: 'loading' }
  | { kind: 'no-cv' }
  | { kind: 'failed'; message: string }
  | { kind: 'ready' };

/** "17 Oct", or "17 Oct 2025" for another year. */
export function shortDate(iso: string, today = new Date()): string {
  const d = new Date(iso);
  const sameYear = d.getFullYear() === today.getFullYear();
  return formatDate(d, { day: 'numeric', month: 'short', ...(sameYear ? {} : { year: 'numeric' }) });
}

/**
 * The offers a candidate kept: saved for later, and liked. Both leave the
 * deck, so this page is where the candidate finds them again to apply on
 * the original site. Removing a saved offer logs an "unsave"; opening an
 * offer logs an "open", the strongest online signal short of applying.
 */
@Component({
  selector: 'km-saved',
  imports: [NgTemplateOutlet, MatButtonModule, MatIconModule, MatSnackBarModule, MatTooltipModule, RouterLink, StateMessage, TranslocoPipe],
  templateUrl: './saved.html',
  styleUrl: './saved.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class Saved implements OnInit {
  private readonly api = inject(CandidateApi);
  private readonly session = inject(CandidateSession);
  private readonly snack = inject(MatSnackBar);
  private readonly destroyRef = inject(DestroyRef);

  protected readonly load = signal<Load>({ kind: 'loading' });
  protected readonly saved = signal<KeptOffer[]>([]);
  protected readonly liked = signal<KeptOffer[]>([]);
  protected readonly date = shortDate;

  private candidateId = 0;

  ngOnInit(): void {
    this.start();
  }

  /** After a failed load: ask again, from the loading state. */
  protected retry(): void {
    this.load.set({ kind: 'loading' });
    this.start();
  }

  private start(): void {
    const id = this.session.id();
    if (id === null) {
      this.load.set({ kind: 'no-cv' });
      return;
    }
    this.candidateId = id;
    forkJoin({ saved: this.api.saved(id), liked: this.api.liked(id) })
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: ({ saved, liked }) => {
          this.saved.set(saved.map(({ saved_at, ...o }) => ({ ...o, at: saved_at })));
          // An offer both liked and saved is listed once, with the saved ones.
          const savedIds = new Set(saved.map((o) => o.offer_id));
          this.liked.set(liked.filter((o) => !savedIds.has(o.offer_id)).map(({ liked_at, ...o }) => ({ ...o, at: liked_at })));
          this.load.set({ kind: 'ready' });
        },
        error: (err: HttpErrorResponse) => {
          if (err.status === 404) {
            this.session.forget();
            this.load.set({ kind: 'no-cv' });
          } else {
            this.load.set({ kind: 'failed', message: problemText(err) });
          }
        },
      });
  }

  /** The link opens the offer itself; this only logs it. */
  protected opened(offer: KeptOffer): void {
    this.log(offer.offer_id, 'open').subscribe({ error: () => undefined });
  }

  /**
   * Remove from the saved list at once, then log the unsave. "Undo" saves
   * it again, at the same place: an unsave is corrected by a new save.
   */
  protected remove(offer: KeptOffer): void {
    const index = this.saved().indexOf(offer);
    this.saved.update((list) => list.filter((o) => o !== offer));
    this.log(offer.offer_id, 'unsave').subscribe({
      next: () => {
        this.snack
          .open(t('saved.removedSnack', { title: offer.title }), t('deck.undo'), { duration: 5000 })
          .onAction()
          .subscribe(() => this.restore(offer, index));
      },
      error: () => {
        this.putBack(offer, index);
        this.snack.open(t('saved.removeFailed'), t('deck.ok'), { duration: 6000 });
      },
    });
  }

  private restore(offer: KeptOffer, index: number): void {
    this.putBack(offer, index);
    this.log(offer.offer_id, 'save').subscribe({
      error: () => {
        this.saved.update((list) => list.filter((o) => o !== offer));
        this.snack.open(t('saved.restoreFailed'), t('deck.ok'), { duration: 6000 });
      },
    });
  }

  private putBack(offer: KeptOffer, index: number): void {
    this.saved.update((list) => [...list.slice(0, index), offer, ...list.slice(index)]);
  }

  private log(offerId: number, action: FeedbackAction) {
    return this.api.react(this.candidateId, { offer_id: offerId, action }).pipe(takeUntilDestroyed(this.destroyRef));
  }
}
