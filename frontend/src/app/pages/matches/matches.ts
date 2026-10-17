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

/** A reaction that takes the card off the deck. */
export type Reaction = Swipe | 'save';

/** Deck messages open at the top: at the bottom they would cover Undo and the reaction buttons. */
const TOP = { verticalPosition: 'top' } as const;

const PAST: Record<Reaction, string> = { like: 'Liked', dismiss: 'Passed', save: 'Saved' };

const KEYS: Record<string, Reaction | 'undo'> = {
  ArrowRight: 'like',
  ArrowLeft: 'dismiss',
  ArrowUp: 'save',
  Backspace: 'undo',
};

/** One reaction of this visit, with the id of its event once the server has it. */
interface Done {
  item: DeckItem;
  reaction: Reaction;
  eventId: number | null;
}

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
 * Right is "like", left is "pass" (logged as "dismiss"), by drag, by the
 * buttons or by the arrow keys; "save" keeps an offer for later without
 * deciding (↑). Each reaction is posted to the feedback endpoint, which
 * records it with the ranking configuration; the server then leaves reacted
 * offers out of the next ranking, so a candidate who comes back sees new
 * cards. Undo (Backspace) walks the reactions of this visit back, one at a
 * time, and opening the original offer is logged without leaving the deck.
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
  protected readonly counts = signal<Record<Reaction, number>>({ like: 0, dismiss: 0, save: 0 });
  /** Reactions of this visit, oldest first: what Undo walks back. */
  protected readonly history = signal<Done[]>([]);
  /** Requests on their way (reactions and undos). */
  protected readonly inFlight = signal(0);
  /** Read by screen readers after each reaction. */
  protected readonly announce = signal('');

  /** The front card's horizontal offset while dragged, and whether it follows the pointer. */
  protected readonly dx = signal(0);
  protected readonly dragging = signal(false);
  /** The card flying out, and where to. */
  protected readonly leaving = signal<{ id: number; dir: Reaction } | null>(null);

  protected readonly visible = computed(() => this.queue().slice(0, VISIBLE));
  protected readonly front = computed(() => this.queue()[0] ?? null);
  protected readonly likeLean = computed(() => (this.dx() > 0 ? lean(this.dx(), this.width()) : 0));
  protected readonly passLean = computed(() => (this.dx() < 0 ? lean(this.dx(), this.width()) : 0));
  protected readonly done = computed(() => this.queue().length === 0 && this.exhausted());
  protected readonly busy = computed(() => this.leaving() !== null);
  protected readonly canUndo = computed(() => this.history().length > 0);
  protected readonly tally = computed(() => {
    const c = this.counts();
    const parts = [c.like && `${c.like} liked`, c.save && `${c.save} saved`, c.dismiss && `${c.dismiss} passed`];
    return parts.filter(Boolean).join(', ');
  });

  private candidateId = 0;
  private nextRank = 1;
  private undoQueued = false;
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
    const k = Math.min(100, this.queue().length + this.inFlight() + BATCH);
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

  /** Like, pass or save the front card: fly it out, then post the reaction. */
  protected react(reaction: Reaction): void {
    const item = this.front();
    if (!item || this.busy()) return;
    this.dragging.set(false);
    this.leaving.set({ id: item.rec.offer_id, dir: reaction });
    setTimeout(() => this.settle(item, reaction), this.reducedMotion ? 0 : FLY_MS);
  }

  /** Kept as the gesture's name: a drag decides between like and dismiss. */
  protected swipe(dir: Swipe): void {
    this.react(dir);
  }

  private settle(item: DeckItem, reaction: Reaction): void {
    this.queue.update((q) => q.filter((i) => i !== item));
    this.leaving.set(null);
    this.dx.set(0);
    this.count(reaction, +1);
    const next = this.front();
    this.announce.set(`${PAST[reaction]} ${offerName(item.rec)}.` + (next ? ` Next: ${offerName(next.rec)}.` : ''));
    const entry: Done = { item, reaction, eventId: null };
    this.history.update((h) => [...h, entry]);
    this.post(entry);
    if (reaction === 'save') {
      this.snack
        .open('Saved for later. Find it under Saved.', 'Undo', { ...TOP, duration: 5000 })
        .onAction()
        .subscribe(() => this.undo());
    }
    if (this.queue().length <= REFILL_AT) this.refill();
  }

  /**
   * Log the reaction and keep its event id, which an undo needs. If the
   * post fails, the card comes back to the front: a reaction the server did
   * not record would otherwise reappear on the next visit, and the
   * candidate would not know why.
   */
  private post(entry: Done): void {
    this.inFlight.update((n) => n + 1);
    this.api
      .react(this.candidateId, {
        offer_id: entry.item.rec.offer_id,
        action: entry.reaction,
        position: entry.item.rank,
        score: entry.item.rec.score,
      })
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (event) => {
          entry.eventId = event.id;
          this.settled();
        },
        error: () => {
          this.history.update((h) => h.filter((e) => e !== entry));
          this.count(entry.reaction, -1);
          this.queue.update((q) => [entry.item, ...q]);
          this.snack.open('Your reaction was not saved: the API did not answer. The offer is back on top.', 'OK', { ...TOP, duration: 6000 });
          this.settled();
        },
      });
  }

  /** A request ended: run an undo that was asked while reactions were on their way. */
  private settled(): void {
    this.inFlight.update((n) => n - 1);
    if (this.undoQueued && this.inFlight() === 0) {
      this.undoQueued = false;
      this.undo();
    }
  }

  /**
   * Bring back the last card reacted to. The server only undoes the most
   * recent reaction still in effect, so undos wait for the reactions on
   * their way and go one at a time: the order the server sees is the order
   * of the candidate's actions.
   */
  protected undo(): void {
    if (this.busy()) return;
    if (this.inFlight() > 0) {
      this.undoQueued = true;
      return;
    }
    const entry = this.history().at(-1);
    if (!entry || entry.eventId === null) return;
    this.history.update((h) => h.slice(0, -1));
    this.count(entry.reaction, -1);
    this.queue.update((q) => [entry.item, ...q]);
    this.announce.set(`Undone. ${offerName(entry.item.rec)} is back on top.`);
    this.inFlight.update((n) => n + 1);
    this.api
      .undo(this.candidateId, entry.eventId)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: () => this.settled(),
        error: () => {
          // The reaction still stands on the server: show the deck as it is there.
          this.queue.update((q) => q.filter((i) => i !== entry.item));
          this.count(entry.reaction, +1);
          this.snack.open('The undo was not saved: the API did not answer. Your reaction still stands.', 'OK', { ...TOP, duration: 6000 });
          this.settled();
        },
      });
  }

  /** Log that the candidate opened the original offer. The card stays: opening is not a decision. */
  protected opened(item: DeckItem): void {
    this.api
      .react(this.candidateId, { offer_id: item.rec.offer_id, action: 'open', position: item.rank, score: item.rec.score })
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({ error: () => undefined });   // a missed "open" only loses a signal, never the candidate's work
  }

  private count(reaction: Reaction, delta: number): void {
    this.counts.update((c) => ({ ...c, [reaction]: Math.max(0, c[reaction] + delta) }));
  }

  /** ← passes, → likes, ↑ saves, Backspace undoes, when focus is not in a field or on a link. */
  @HostListener('document:keydown', ['$event'])
  protected onKey(event: KeyboardEvent): void {
    if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey) return;
    const target = event.target;
    if (target instanceof Element &&
        target.closest('input, textarea, select, [contenteditable], a, .mat-mdc-snack-bar-container')) return;
    const action = KEYS[event.key];
    if (!action) return;
    event.preventDefault();
    if (action === 'undo') this.undo();
    else this.react(action);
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
      if (out.dir === 'save') return `translateY(-${this.height() + 120}px) scale(0.92)`;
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

  private height(): number {
    return this.stage()?.nativeElement.clientHeight || 600;
  }
}
