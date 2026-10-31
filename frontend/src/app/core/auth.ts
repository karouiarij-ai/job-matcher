import { HttpClient, HttpErrorResponse, HttpInterceptorFn } from '@angular/common/http';
import { Injectable, computed, inject, signal } from '@angular/core';
import { CanMatchFn, Route, Router, UrlSegment } from '@angular/router';
import { Observable, catchError, firstValueFrom, map, of, switchMap, tap, throwError } from 'rxjs';

import { API } from './api/api';
import { CandidateSummary, UserOut } from './api/models';
import { CandidateSession } from './candidate-session';
import { Lang, LanguageService } from './i18n/language';
import { isNoAnswer } from './pwa';

/**
 * The signed-in account, and which of its CVs the interface works on.
 *
 * The session itself is an HttpOnly cookie set by the API: this code never
 * sees the token, so a script injected into the page cannot steal it. What
 * the app keeps is only who is signed in, read from GET /auth/me when the
 * app starts and after signing in.
 *
 * The CV is the account's newest one that did not fail: uploading a CV makes
 * it the current one, and a failed upload leaves the previous CV in place.
 */
@Injectable({ providedIn: 'root' })
export class AuthService {
  private readonly http = inject(HttpClient);
  private readonly candidate = inject(CandidateSession);
  private readonly language = inject(LanguageService);

  private readonly current = signal<UserOut | null>(null);
  readonly user = this.current.asReadonly();
  readonly signedIn = computed(() => this.current() !== null);
  readonly isAdmin = computed(() => this.current()?.role === 'admin');
  /** The start-up check got no answer (offline): who is signed in is not known yet. */
  readonly unknown = signal(false);

  /** At start-up: who is signed in, and their CV. Never fails: offline means signed out. */
  restore(): Promise<void> {
    return firstValueFrom(
      this.http.get<UserOut>(`${API}/auth/me`).pipe(
        switchMap((user) => this.enter(user)),
        map(() => {
          this.unknown.set(false);
          return undefined;
        }),
        catchError((err: unknown) => {
          this.clear();
          this.unknown.set(isNoAnswer(err));
          return of(undefined);
        }),
      ),
    );
  }

  signIn(email: string, password: string): Observable<UserOut> {
    return this.http
      .post<UserOut>(`${API}/auth/login`, { email, password })
      .pipe(switchMap((user) => this.enter(user)));
  }

  /** The new account keeps the language its sign-up page was shown in. */
  register(email: string, password: string, language: Lang | null = this.language.lang()): Observable<UserOut> {
    return this.http
      .post<UserOut>(`${API}/auth/register`, { email, password, language })
      .pipe(switchMap((user) => this.enter(user)));
  }

  /** Ends the session on the server too; the local state is cleared even if the call fails. */
  signOut(): Observable<void> {
    return this.http.post<void>(`${API}/auth/logout`, {}).pipe(
      catchError(() => of(undefined)),
      tap(() => this.clear()),
      map(() => undefined),
    );
  }

  /**
   * The person picked a language: shown at once, kept on this device, and
   * saved with the account when signed in, so every device opens in it. A
   * failed save keeps the switch: the language is a comfort, not data.
   */
  chooseLanguage(lang: Lang): void {
    void this.language.choose(lang);
    if (!this.current()) return;
    this.http.patch<UserOut>(`${API}/auth/me`, { language: lang })
      .pipe(catchError(() => of(null)))
      .subscribe((user) => {
        if (user) this.current.set(user);
      });
  }

  /** The API said 401: the session ended on the server (expired, or signed out elsewhere). */
  expire(): void {
    this.clear();
  }

  private enter(user: UserOut): Observable<UserOut> {
    this.current.set(user);
    void this.language.adopt(user.language);
    return this.http.get<CandidateSummary[]>(`${API}/candidates`).pipe(
      tap((cvs) => {
        const cv = cvs.find((c) => c.status !== 'failed');
        if (cv) this.candidate.remember(cv.id);
        else this.candidate.forget();
      }),
      catchError((err) => (err instanceof HttpErrorResponse && err.status === 401
        ? throwError(() => err)
        : of([]))),
      map(() => user),
    );
  }

  private clear(): void {
    this.current.set(null);
    this.candidate.forget();
  }
}

/** Where to go after signing in: the page asked for, if it is one of ours. */
/** Pages that need a CV: without one, the upload page comes first. */
const NEEDS_CV = ['/matches', '/saved', '/profile'];

/** Where to go after signing in: the page asked for, unless it needs a CV the account does not have yet. */
export function landing(next: string | null, hasCv: boolean): string {
  if (!hasCv) return next && !NEEDS_CV.some((p) => next.startsWith(p)) ? next : '/upload';
  return next ?? '/matches';
}

export function safeNext(next: string | null | undefined): string | null {
  return next && next.startsWith('/') && !next.startsWith('//') && !next.startsWith('/sign-') ? next : null;
}

function signInAt(router: Router, next: string) {
  return router.createUrlTree(['/sign-in'], { queryParams: { next } });
}

function urlOf(segments: UrlSegment[]): string {
  return '/' + segments.map((s) => s.path).join('/');
}

/** Candidate pages: signed-in accounts only; others go to sign-in and come back after. */
export const signedInGuard: CanMatchFn = (_route: Route, segments: UrlSegment[]) => {
  const auth = inject(AuthService);
  return auth.signedIn() || signInAt(inject(Router), urlOf(segments));
};

/**
 * The lab: admin accounts only. canMatch rather than canActivate, so the
 * lab's code is not even downloaded by other browsers.
 */
export const adminGuard: CanMatchFn = (_route: Route, segments: UrlSegment[]) => {
  const auth = inject(AuthService);
  const router = inject(Router);
  if (!auth.signedIn()) return signInAt(router, urlOf(segments));
  return auth.isAdmin() || router.parseUrl('/');
};

/** Sign-in and sign-up pages: an account already signed in goes home. */
export const guestGuard: CanMatchFn = () => {
  const auth = inject(AuthService);
  return !auth.signedIn() || inject(Router).parseUrl('/');
};

/**
 * A 401 from the API outside /auth means the session ended on the server:
 * forget the account and send the person to sign in, back to this page after.
 */
export const sessionExpiredInterceptor: HttpInterceptorFn = (req, next) => {
  const auth = inject(AuthService);
  const router = inject(Router);
  return next(req).pipe(
    catchError((err: unknown) => {
      if (err instanceof HttpErrorResponse && err.status === 401
          && req.url.startsWith(`${API}/`) && !req.url.startsWith(`${API}/auth/`) && auth.signedIn()) {
        auth.expire();
        void router.navigateByUrl(signInAt(router, router.url));
      }
      return throwError(() => err);
    }),
  );
};
