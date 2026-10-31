import { DecimalPipe } from '@angular/common';
import { HttpErrorResponse } from '@angular/common/http';
import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  HostListener,
  OnInit,
  computed,
  inject,
  signal,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { MatButtonModule } from '@angular/material/button';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatIconModule } from '@angular/material/icon';
import { MatInputModule } from '@angular/material/input';
import { MatSnackBar, MatSnackBarModule } from '@angular/material/snack-bar';
import { Router, RouterLink } from '@angular/router';
import { TranslocoPipe } from '@jsverse/transloco';

import { CandidateApi } from '../../core/api/api';
import { CandidateDetail } from '../../core/api/models';
import { CandidateSession } from '../../core/candidate-session';
import { activeLang, localeId, t } from '../../core/i18n/language';
import { problemText } from '../../core/ui/problems';
import { StateMessage } from '../../core/ui/state';
import { ChipList } from './chip-list';
import { Positions } from './positions';
import {
  LIMITS,
  ProfileForm,
  USED_FOR,
  changedParts,
  formOf,
  hasProblems,
  isDirty,
  periodsOf,
  partsLabel,
  problemsOf,
  toUpdate,
  yearsOf,
} from './profile-form';

type Load =
  | { kind: 'loading' }
  | { kind: 'no-cv' }
  | { kind: 'processing' }
  | { kind: 'failed'; message: string }
  | { kind: 'ready' };

/**
 * Profile review: the candidate checks and corrects what the parser found
 * before looking at matches (functional scope, step 3 of the specification).
 *
 * The whole profile is edited locally and sent in one PUT: the server
 * re-embeds only the fields whose text changed, in one transaction, so the
 * deck always ranks with a profile and vectors that belong together.
 */
@Component({
  selector: 'km-profile',
  imports: [
    ChipList,
    Positions,
    DecimalPipe,
    TranslocoPipe,
    MatButtonModule,
    MatFormFieldModule,
    MatIconModule,
    MatInputModule,
    MatSnackBarModule,
    RouterLink,
    StateMessage,
  ],
  templateUrl: './profile.html',
  styleUrl: './profile.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class Profile implements OnInit {
  private readonly api = inject(CandidateApi);
  private readonly session = inject(CandidateSession);
  private readonly router = inject(Router);
  private readonly snack = inject(MatSnackBar);
  private readonly destroyRef = inject(DestroyRef);

  protected readonly limits = LIMITS;
  protected readonly usedFor = USED_FOR;
  /** For the number pipe: 3.5 or 3,5. */
  protected readonly locale = computed(() => localeId(activeLang()));

  protected readonly load = signal<Load>({ kind: 'loading' });
  protected readonly saved = signal<CandidateDetail | null>(null);
  protected readonly form = signal<ProfileForm | null>(null);
  protected readonly saving = signal(false);
  protected readonly saveError = signal<string | null>(null);
  /** Problems are shown once the candidate tries to save, not while typing. */
  protected readonly triedSave = signal(false);

  protected readonly hasCvText = computed(() => {
    const s = this.saved();
    return Boolean(s?.summary || s?.experience_text);
  });
  protected readonly problems = computed(() => {
    const f = this.form();
    return f ? problemsOf(f, this.hasCvText()) : null;
  });
  protected readonly invalid = computed(() => {
    const p = this.problems();
    return p !== null && hasProblems(p);
  });
  protected readonly dirty = computed(() => {
    const f = this.form();
    const s = this.saved();
    return f !== null && s !== null && isDirty(f, s);
  });
  protected readonly changes = computed(() => {
    const f = this.form();
    const s = this.saved();
    return f && s ? changedParts(f, s) : [];
  });
  /** True once the candidate changed a position's dates: the "Was" badge shows only then. */
  protected readonly datesEdited = computed(() => this.changes().includes('dates'));
  protected readonly changesLabel = computed(() => partsLabel(this.changes()));
  /** Years recomputed live from the periods, with the server's own rule. */
  protected readonly years = computed(() => {
    const f = this.form();
    return f ? yearsOf(periodsOf(f.experiences)) : null;
  });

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
    this.api
      .candidate(id)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (c) => {
          if (c.status === 'processing') this.load.set({ kind: 'processing' });
          else if (c.status === 'failed') this.load.set({ kind: 'no-cv' });
          else this.accept(c);
        },
        error: (err: HttpErrorResponse) => {
          if (err.status === 404) {
            this.session.forget();   // unknown id: the database was reset
            this.load.set({ kind: 'no-cv' });
          } else {
            this.load.set({ kind: 'failed', message: problemText(err) });
          }
        },
      });
  }

  /** Warn before closing the tab with unsaved corrections. */
  @HostListener('window:beforeunload', ['$event'])
  protected onBeforeUnload(event: BeforeUnloadEvent): void {
    if (this.dirty()) event.preventDefault();
  }

  /** Used by the route's canDeactivate guard. */
  canLeave(): boolean {
    return !this.dirty() || this.saving();
  }

  // ---------------------------------------------------------------- edits

  protected patch(change: Partial<ProfileForm>): void {
    this.form.update((f) => (f ? { ...f, ...change } : f));
    this.saveError.set(null);
  }

  protected discard(): void {
    const s = this.saved();
    if (s) this.accept(s);
  }

  // ---------------------------------------------------------------- save

  /** Save, then go to the deck when `thenMatches` (the main button). */
  protected save(thenMatches: boolean): void {
    this.triedSave.set(true);
    if (this.invalid()) {
      this.saveError.set(t('profile.errors.fixFirst'));
      return;
    }
    if (!this.dirty()) {
      if (thenMatches) this.router.navigateByUrl('/matches');
      return;
    }
    const id = this.saved()!.id;
    const parts = this.changes();
    this.saving.set(true);
    this.saveError.set(null);
    this.api
      .updateProfile(id, toUpdate(this.form()!))
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (c) => {
          this.saving.set(false);
          this.accept(c);
          const ref = this.snack.open(
            t('profile.savedSnack', { parts: partsLabel(parts) }),
            thenMatches ? undefined : t('profile.seeMatchesShort'),
            { duration: 5000 },
          );
          ref.onAction().subscribe(() => this.router.navigateByUrl('/matches'));
          if (thenMatches) this.router.navigateByUrl('/matches');
        },
        error: (err: HttpErrorResponse) => {
          this.saving.set(false);
          this.saveError.set(saveErrorMessage(err));
        },
      });
  }

  private accept(c: CandidateDetail): void {
    this.saved.set(c);
    this.form.set(formOf(c));
    this.triedSave.set(false);
    this.load.set({ kind: 'ready' });
  }
}

/** What to tell the candidate when PUT /candidates/{id}/profile fails. */
export function saveErrorMessage(err: HttpErrorResponse): string {
  switch (err.status) {
    case 0:
      return t('profile.errors.noAnswer');
    case 404:
      return t('profile.errors.gone');
    case 409:
      return t('profile.errors.stillReading');
    case 422:
      // The API's one refusal of a whole profile (routers/candidates.py); others are field limits.
      return typeof err.error?.detail === 'string' && err.error.detail.includes('needs a title')
        ? t('profile.errors.refusedEmpty')
        : t('profile.errors.refused');
    default:
      return t('profile.errors.failed', { status: err.status });
  }
}
