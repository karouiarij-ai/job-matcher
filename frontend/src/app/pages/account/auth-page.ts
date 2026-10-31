import { HttpErrorResponse } from '@angular/common/http';
import { ChangeDetectionStrategy, Component, computed, inject, input, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButtonModule } from '@angular/material/button';
import { ErrorStateMatcher } from '@angular/material/core';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatIconModule } from '@angular/material/icon';
import { MatInputModule } from '@angular/material/input';
import { Router, RouterLink } from '@angular/router';
import { TranslocoPipe } from '@jsverse/transloco';

import { AuthService, landing, safeNext } from '../../core/auth';
import { t } from '../../core/i18n/language';

export { landing } from '../../core/auth';
import { CandidateSession } from '../../core/candidate-session';

export type AuthMode = 'sign-in' | 'sign-up';

/** Same rule as the API (app/accounts.py), checked here first to answer at once. */
export const PASSWORD_MIN = 8;
const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

/**
 * Sign in and create an account: one page, two modes (route data `mode`).
 *
 * After signing in the person lands where they were going (`?next=`), or on
 * their matches when they have a CV, or on the upload page when they do not.
 */
@Component({
  selector: 'km-auth-page',
  imports: [FormsModule, MatButtonModule, MatFormFieldModule, MatIconModule, MatInputModule, RouterLink, TranslocoPipe],
  templateUrl: './auth-page.html',
  styleUrl: './auth-page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class AuthPage {
  private readonly auth = inject(AuthService);
  private readonly candidate = inject(CandidateSession);
  private readonly router = inject(Router);

  /** From the route data. */
  readonly mode = input<AuthMode>('sign-in');
  /** From the query string: the page to open after signing in. */
  readonly next = input<string | undefined>();

  protected readonly signUp = computed(() => this.mode() === 'sign-up');
  protected readonly passwordMin = PASSWORD_MIN;

  protected email = '';
  protected password = '';
  protected readonly showPassword = signal(false);
  protected readonly submitted = signal(false);
  protected readonly busy = signal(false);
  protected readonly error = signal<string | null>(null);

  /**
   * The fields turn red only for our own checks. Material's default also
   * reddens an empty required field once the form was submitted, which after
   * a wrong password (the field is emptied) doubled the server's message.
   */
  protected readonly emailState: ErrorStateMatcher = { isErrorState: () => this.submitted() && !!this.emailProblem() };
  protected readonly passwordState: ErrorStateMatcher = {
    isErrorState: () => this.submitted() && !!this.passwordProblem(),
  };

  /** The other mode keeps `next`, so switching does not lose where the person was going. */
  protected readonly switchQuery = computed(() => (safeNext(this.next()) ? { next: this.next() } : {}));

  protected emailProblem(): string | null {
    const email = this.email.trim();
    if (!email) return t('auth.errors.emailMissing');
    return EMAIL.test(email) ? null : t('auth.errors.emailInvalid');
  }

  protected passwordProblem(): string | null {
    if (!this.password) return t('auth.errors.passwordMissing');
    if (this.signUp() && this.password.length < PASSWORD_MIN) return t('auth.errors.passwordShort', { min: PASSWORD_MIN });
    return null;
  }

  protected submit(): void {
    this.submitted.set(true);
    this.error.set(null);
    if (this.emailProblem() || this.passwordProblem() || this.busy()) return;
    this.busy.set(true);
    const email = this.email.trim();
    const call = this.signUp() ? this.auth.register(email, this.password) : this.auth.signIn(email, this.password);
    call.subscribe({
      next: () => {
        void this.router.navigateByUrl(landing(safeNext(this.next()), this.candidate.hasCv()));
      },
      error: (err: HttpErrorResponse) => {
        this.busy.set(false);
        // The password is cleared for safety; the field checks restart, so the
        // empty field does not add "Enter your password" under the server's answer.
        this.password = '';
        this.submitted.set(false);
        this.error.set(authErrorMessage(err, this.signUp()));
      },
    });
  }
}

/** The API's refusals (app/accounts.py), recognised by their English text and said in the interface language. */
const API_PROBLEMS: Record<string, string> = {
  'Enter a valid email address': 'auth.errors.emailInvalid',
  'Do not use your email address as the password': 'auth.errors.passwordIsEmail',
};

/**
 * The API answers in English (its messages are also read in logs and in
 * /docs); the interface says the same thing in its own language, keyed on
 * the status code, and on the text for the few 422 cases.
 */
export function authErrorMessage(err: HttpErrorResponse, signUp: boolean): string {
  const detail = typeof err.error?.detail === 'string' ? err.error.detail : null;
  if (err.status === 0) return t('auth.errors.noAnswer');
  if (err.status === 401) return t('auth.errors.wrong');
  if (err.status === 409) return t('auth.errors.taken');
  if (err.status === 429) {
    const minutes = detail?.match(/(\d+)\s*min/)?.[1];
    return minutes ? t('auth.errors.tooManyIn', { minutes }) : t('auth.errors.tooMany');
  }
  if (err.status === 422 && detail) {
    const known = API_PROBLEMS[detail.replace(/\.$/, '')];
    if (known) return t(known);
    const min = detail.match(/at least (\d+) characters/)?.[1];
    if (min) return t('auth.errors.passwordShort', { min });
    const max = detail.match(/at most (\d+) characters/)?.[1];
    if (max) return t('auth.errors.passwordLong', { max });
    return detail.endsWith('.') ? detail : `${detail}.`;
  }
  return t(signUp ? 'auth.errors.signUpFailed' : 'auth.errors.signInFailed');
}
