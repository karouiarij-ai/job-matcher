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
import { MatCheckboxModule } from '@angular/material/checkbox';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatIconModule } from '@angular/material/icon';
import { MatInputModule } from '@angular/material/input';
import { MatSnackBar, MatSnackBarModule } from '@angular/material/snack-bar';
import { Router, RouterLink } from '@angular/router';

import { CandidateApi } from '../../core/api/api';
import { CandidateDetail } from '../../core/api/models';
import { CandidateSession } from '../../core/candidate-session';
import { ChipList } from './chip-list';
import {
  ExperienceRow,
  LIMITS,
  PeriodRow,
  ProfileForm,
  USED_FOR,
  changedParts,
  currentMonth,
  emptyExperience,
  emptyPeriod,
  formOf,
  hasProblems,
  isDirty,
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
    DecimalPipe,
    MatButtonModule,
    MatCheckboxModule,
    MatFormFieldModule,
    MatIconModule,
    MatInputModule,
    MatSnackBarModule,
    RouterLink,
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
  protected readonly thisMonth = currentMonth();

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
  /** Years recomputed live from the periods, with the server's own rule. */
  protected readonly years = computed(() => {
    const f = this.form();
    return f ? yearsOf(f.periods) : null;
  });

  ngOnInit(): void {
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
            this.load.set({ kind: 'failed', message: 'Your profile could not be loaded. Check that the API is running, then reload.' });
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

  protected setExperience(row: ExperienceRow, change: Partial<ExperienceRow>): void {
    this.patch({ experiences: this.form()!.experiences.map((e) => (e.key === row.key ? { ...e, ...change } : e)) });
  }

  protected addExperience(): void {
    this.patch({ experiences: [...this.form()!.experiences, emptyExperience()] });
  }

  protected removeExperience(row: ExperienceRow): void {
    this.patch({ experiences: this.form()!.experiences.filter((e) => e.key !== row.key) });
  }

  protected setPeriod(row: PeriodRow, change: Partial<PeriodRow>): void {
    this.patch({ periods: this.form()!.periods.map((p) => (p.key === row.key ? { ...p, ...change } : p)) });
  }

  protected toggleCurrent(row: PeriodRow, current: boolean): void {
    this.setPeriod(row, { end: current ? null : this.thisMonth });
  }

  protected addPeriod(): void {
    this.patch({ periods: [...this.form()!.periods, emptyPeriod()] });
  }

  protected removePeriod(row: PeriodRow): void {
    this.patch({ periods: this.form()!.periods.filter((p) => p.key !== row.key) });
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
      this.saveError.set('Some fields need a fix before saving: they are marked in red.');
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
            `Saved: ${parts.join(', ')}. Your matches now use the corrected profile.`,
            thenMatches ? undefined : 'See matches',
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
      return 'The server does not answer. Your corrections are still here: try again in a moment.';
    case 404:
      return 'This profile no longer exists on the server. Upload your CV again.';
    case 409:
      return 'Your CV is still being read. Wait until it is ready, then save.';
    case 422:
      return typeof err.error?.detail === 'string'
        ? `The server refused the profile: ${err.error.detail}.`
        : 'The server refused one of the values. Check the fields marked in red.';
    default:
      return `Saving failed (error ${err.status}). Your corrections are still here: try again.`;
  }
}
