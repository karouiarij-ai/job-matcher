import { HttpErrorResponse } from '@angular/common/http';
import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  ElementRef,
  HostListener,
  OnInit,
  computed,
  inject,
  signal,
  viewChild,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { MatButtonModule } from '@angular/material/button';
import { MatIconModule } from '@angular/material/icon';
import { MatSnackBar, MatSnackBarModule } from '@angular/material/snack-bar';
import { RouterLink } from '@angular/router';

import { CandidateApi } from '../../core/api/api';
import { RecommendationOut, SkillsMode } from '../../core/api/models';
import { CandidateSession } from '../../core/candidate-session';
import { MatchCard } from './match-card';
import { offerName } from './match-explain';
import { Swipe, axisOf, decide, lean } from './swipe';

/** Offers asked for at a time. */
export const BATCH = 10;
/** Ask for more when this few cards are left, so the deck never runs dry mid-swipe. */
export const REFILL_AT = 3;
/** Cards rendered: the front one and two peeking behind it. */
export const VISIBLE = 3;
/** Duration of the fly-out, kept in sync with the stylesheet. */
const FLY_MS = 320;

export interface DeckItem {
  rec: RecommendationOut;
  /** 1-based position in this deck: sent with the reaction as `position`. */
  rank: number;
}

type Load =
  | { kind: 'loading' }
  | { kind: 'no-cv' }
  | { kind: 'processing' }
  | { kind: 'failed'; message: string }
  | { kind: 'ready' };

interface Drag {
  pointerId: number;
  x0: number;
  y0: number;
  axis: 'x' | 'y' | null;
  dx: number;
  /** Last two samples, for the release speed. */
  lastX: number;
  lastT: number;
  vx: number;
}

/**
 * The swipe deck: the candidate's recommendations, one explained card at a
 * time (functional scope, steps 4 and 5 of the specification).
 *
 * Right is "like", left is "pass" (logged as "dismiss"), by drag, by the two
 * buttons or by the arrow keys. Each reaction is posted to the feedback
 * endpoint, which records it with the ranking configuration; the server then
 * leaves reacted offers out of the next ranking, so a candidate who comes
 * back sees new cards.
 */
@Component({
  selector: 'km-matches',
  imports: [MatButtonModule, MatIconModule, MatSnackBarModule, MatchCard, RouterLink],
  templateUrl: './matches.html',
  styleUrl: './matches.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class Matches implements OnInit {
  private readonly api = inject(CandidateApi);
  private readonly session = inject(CandidateSession);
  private readonly snack = inject(MatSnackBar);
  private readonly destroyRef = inject(DestroyRef);
  private readonly stage = viewChild<ElementRef<HTMLElement>>('stage');

  protected readonly load = signal<Load>({ kind: 'loading' });
  protected readonly profileTitle = signal<string | null>(null);
  protected readonly skillsMode = signal<SkillsMode | null>(null);
  protected readonly queue = signal<DeckItem[]>([]);
  protected readonly fetching = signal(false);
  protected readonly exhausted = signal(false);
  protected readonly fetchError = signal<string | null>(null);
  protected readonly liked = signal(0);
  protected readonly passed = signal(0);
  /** Read by screen readers after each reaction. */
  protected readonly announce = signal('');

  /** The front card's horizontal offset while dragged, and whether it follows the pointer. */
  protected readonly dx = signal(0);
  protected readonly dragging = signal(false);
  /** The card flying out, and where to. */
  protected readonly leaving = signal<{ id: number; dir: Swipe } | null>(null);

  protected readonly visible = computed(() => this.queue().slice(0, VISIBLE));
  protected readonly front = computed(() => this.queue()[0] ?? null);
  protected readonly likeLean = computed(() => (this.dx() > 0 ? lean(this.dx(), this.width()) : 0));
  protected readonly passLean = computed(() => (this.dx() < 0 ? lean(this.dx(), this.width()) : 0));
  protected readonly done = computed(() => this.queue().length === 0 && this.exhausted());
  protected readonly busy = computed(() => this.leaving() !== null);

  private candidateId = 0;
  private nextRank = 1;
  private inFlight = 0;
  /** Every offer this deck has held, so a refill never brings a card back. */
  private readonly seen = new Set<number>();
  private drag: Drag | null = null;
  private readonly reducedMotion =
    typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches;

  ngOnInit(): void {
    const id = this.session.id();
    if (id === null) {
      this.load.set({ kind: 'no-cv' });
      return;
    }
    this.candidateId = id;
    this.api
      .candidate(id)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (c) => {
          if (c.status === 'processing') return this.load.set({ kind: 'processing' });
          if (c.status === 'failed') return this.load.set({ kind: 'no-cv' });
          this.profileTitle.set(c.title);
          this.load.set({ kind: 'ready' });
          this.refill();
        },
        error: (err: HttpErrorResponse) => {
          if (err.status === 404) {
            this.session.forget();
            this.load.set({ kind: 'no-cv' });
          } else {
            this.load.set({ kind: 'failed', message: 'Your matches could not be loaded. Check that the API is running, then reload.' });
          }
        },
      });
  }

  // ---------------------------------------------------------------- loading

  /**
   * Ask for the next offers. The server leaves out offers already reacted
   * to, but not the cards still in the deck or the reactions on their way,
   * so k covers those too and the response is filtered against `seen`.
   */
  protected refill(): void {
    if (this.fetching() || this.exhausted()) return;
    const k = Math.min(100, this.queue().length + this.inFlight + BATCH);
    this.fetching.set(true);
    this.fetchError.set(null);
    this.api
      .recommendations(this.candidateId, { k })
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (res) => {
          this.fetching.set(false);
          this.skillsMode.set(res.skills_mode);
          const fresh = res.items.filter((r) => !this.seen.has(r.offer_id));
          fresh.forEach((r) => this.seen.add(r.offer_id));
          this.queue.update((q) => [...q, ...fresh.map((rec) => ({ rec, rank: this.nextRank++ }))]);
          // Fewer offers than asked: the catalog has no more for this profile.
          // No new card although the server had more: stop rather than loop.
          if (res.items.length < k || fresh.length === 0) this.exhausted.set(true);
        },
        error: (err: HttpErrorResponse) => {
          this.fetching.set(false);
          this.fetchError.set(
            err.status === 409
              ? 'Your profile is being updated. Try again in a moment.'
              : 'New matches could not be loaded. Check that the API is running.',
          );
        },
      });
  }

  // ---------------------------------------------------------------- reactions

  /** Like or pass the front card: fly it out, then post the reaction. */
  protected swipe(dir: Swipe): void {
    const item = this.front();
    if (!item || this.busy()) return;
    this.dragging.set(false);
    this.leaving.set({ id: item.rec.offer_id, dir });
    setTimeout(() => this.settle(item, dir), this.reducedMotion ? 0 : FLY_MS);
  }

  private settle(item: DeckItem, dir: Swipe): void {
    this.queue.update((q) => q.filter((i) => i !== item));
    this.leaving.set(null);
    this.dx.set(0);
    (dir === 'like' ? this.liked : this.passed).update((n) => n + 1);
    const next = this.front();
    this.announce.set(
      `${dir === 'like' ? 'Liked' : 'Passed'} ${offerName(item.rec)}.` + (next ? ` Next: ${offerName(next.rec)}.` : ''),
    );
    this.post(item, dir);
    if (this.queue().length <= REFILL_AT) this.refill();
  }

  /**
   * Log the reaction. If it fails, the card comes back to the front: a
   * reaction the server did not record would otherwise reappear on the next
   * visit, and the candidate would not know why.
   */
  private post(item: DeckItem, dir: Swipe): void {
    this.inFlight++;
    this.api
      .react(this.candidateId, {
        offer_id: item.rec.offer_id,
        action: dir === 'like' ? 'like' : 'dismiss',
        position: item.rank,
        score: item.rec.score,
      })
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: () => this.inFlight--,
        error: () => {
          this.inFlight--;
          (dir === 'like' ? this.liked : this.passed).update((n) => Math.max(0, n - 1));
          this.queue.update((q) => [item, ...q]);
          this.snack.open('Your reaction was not saved: the API did not answer. The offer is back on top.', 'OK', {
            duration: 6000,
          });
        },
      });
  }

  /** ← passes, → likes, when focus is not in a field or on a link. */
  @HostListener('document:keydown', ['$event'])
  protected onKey(event: KeyboardEvent): void {
    if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey) return;
    const target = event.target;
    if (target instanceof Element &&
        target.closest('input, textarea, select, [contenteditable], a, .mat-mdc-snack-bar-container')) return;
    if (event.key === 'ArrowRight') {
      event.preventDefault();
      this.swipe('like');
    } else if (event.key === 'ArrowLeft') {
      event.preventDefault();
      this.swipe('dismiss');
    }
  }

  // ---------------------------------------------------------------- drag

  /**
   * Pointer events cover mouse, touch and pen with one code path. The card
   * keeps `touch-action: pan-y`, so the browser still scrolls the
   * explanation vertically; a gesture becomes a swipe only once it moves
   * more sideways than down (axisOf).
   */
  protected onDown(event: PointerEvent): void {
    if (this.busy() || !event.isPrimary || event.button !== 0) return;
    if (event.target instanceof Element && event.target.closest('button, a')) return;
    this.drag = {
      pointerId: event.pointerId, x0: event.clientX, y0: event.clientY, axis: null,
      dx: 0, lastX: event.clientX, lastT: event.timeStamp, vx: 0,
    };
  }

  protected onMove(event: PointerEvent): void {
    const d = this.drag;
    if (!d || event.pointerId !== d.pointerId) return;
    const dx = event.clientX - d.x0;
    if (d.axis === null) {
      d.axis = axisOf(dx, event.clientY - d.y0);
      if (d.axis === 'y') return void (this.drag = null);
      if (d.axis === 'x') {
        (event.currentTarget as HTMLElement).setPointerCapture(event.pointerId);
        this.dragging.set(true);
      }
    }
    if (d.axis !== 'x') return;
    const dt = event.timeStamp - d.lastT;
    if (dt > 0) d.vx = (event.clientX - d.lastX) / dt;
    d.lastX = event.clientX;
    d.lastT = event.timeStamp;
    d.dx = dx;
    this.dx.set(dx);
  }

  protected onUp(event: PointerEvent): void {
    const d = this.drag;
    if (!d || event.pointerId !== d.pointerId) return;
    this.drag = null;
    if (d.axis !== 'x') return;
    // A pause before release cancels the flick: only the distance counts.
    const vx = event.timeStamp - d.lastT > 80 ? 0 : d.vx;
    const decision = decide(d.dx, vx, this.width());
    if (decision) {
      this.swipe(decision);
    } else {
      this.dragging.set(false);
      this.dx.set(0);   // springs back with the stylesheet's transition
    }
  }

  protected onCancel(): void {
    this.drag = null;
    this.dragging.set(false);
    this.dx.set(0);
  }

  // ---------------------------------------------------------------- view

  /** Transform of the card at index i: the front card follows the drag, the others wait behind. */
  protected transform(i: number, id: number): string {
    const out = this.leaving();
    if (i === 0 && out?.id === id) {
      const sign = out.dir === 'like' ? 1 : -1;
      return `translateX(${sign * (this.width() + 160)}px) rotate(${sign * 18}deg)`;
    }
    if (i === 0) return `translateX(${this.dx()}px) rotate(${this.dx() / 22}deg)`;
    // While the front card leaves, the next one already moves up.
    const step = out ? i - 1 : i;
    return `translateY(${step * 14}px) scale(${1 - step * 0.045})`;
  }

  private width(): number {
    return this.stage()?.nativeElement.clientWidth || 400;
  }
}
