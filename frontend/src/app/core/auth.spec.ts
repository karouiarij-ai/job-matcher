import { vi } from 'vitest';
import { HttpClient, provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { Route, Router, UrlSegment, UrlTree, provideRouter } from '@angular/router';

import { CandidateSummary, UserOut } from './api/models';
import { AuthService, adminGuard, guestGuard, safeNext, sessionExpiredInterceptor, signedInGuard } from './auth';
import { CandidateSession } from './candidate-session';

const USER: UserOut = { id: 3, email: 'arij@example.tn', role: 'candidate', language: null, created_at: '' };
const ADMIN: UserOut = { ...USER, role: 'admin' };

function cv(id: number, status: CandidateSummary['status']): CandidateSummary {
  return { id, cv_key: `up_${id}`, source: 'upload', status, stage: null, error: null, title: null,
           language: 'fr', location: null, years_of_experience: null };
}

describe('Auth', () => {
  let http: HttpTestingController;
  let auth: AuthService;
  let session: CandidateSession;

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [
        provideRouter([]),
        provideHttpClient(withInterceptors([sessionExpiredInterceptor])),
        provideHttpClientTesting(),
      ],
    });
    http = TestBed.inject(HttpTestingController);
    auth = TestBed.inject(AuthService);
    session = TestBed.inject(CandidateSession);
  });

  afterEach(() => http.verify());

  async function restoreAs(user: UserOut | null, cvs: CandidateSummary[] = []) {
    const done = auth.restore();
    const me = http.expectOne('/api/auth/me');
    if (user) {
      me.flush(user);
      http.expectOne('/api/candidates').flush(cvs);
    } else {
      me.flush({ detail: 'Sign in first' }, { status: 401, statusText: 'Unauthorized' });
    }
    await done;
  }

  it('restores the account and works on its newest CV that did not fail', async () => {
    await restoreAs(USER, [cv(12, 'failed'), cv(9, 'ready'), cv(4, 'ready')]);
    expect(auth.signedIn()).toBe(true);
    expect(auth.isAdmin()).toBe(false);
    expect(session.id()).toBe(9);
  });

  it('starts signed out when there is no session, or when the API is down', async () => {
    await restoreAs(null);
    expect(auth.signedIn()).toBe(false);
    const done = auth.restore();
    http.expectOne('/api/auth/me').error(new ProgressEvent('error'));
    await done;
    expect(auth.signedIn()).toBe(false);
    expect(session.hasCv()).toBe(false);
  });

  it('signs in, then loads the CV; signing out forgets both', () => {
    let signedIn: UserOut | undefined;
    auth.signIn('arij@example.tn', 's3cret pass').subscribe((u) => (signedIn = u));
    const req = http.expectOne('/api/auth/login');
    expect(req.request.body).toEqual({ email: 'arij@example.tn', password: 's3cret pass' });
    req.flush(ADMIN);
    expect(signedIn).toBeUndefined();                     // not before the CV is known
    http.expectOne('/api/candidates').flush([cv(5, 'ready')]);
    expect(signedIn).toEqual(ADMIN);
    expect(auth.isAdmin()).toBe(true);
    expect(session.id()).toBe(5);

    auth.signOut().subscribe();
    http.expectOne('/api/auth/logout').flush(null, { status: 204, statusText: 'No Content' });
    expect(auth.signedIn()).toBe(false);
    expect(session.hasCv()).toBe(false);
  });

  it('a 401 from another route ends the local session and opens sign-in, back to this page after', async () => {
    await restoreAs(USER, [cv(9, 'ready')]);
    const router = TestBed.inject(Router);
    const navigate = vi.spyOn(router, 'navigateByUrl').mockResolvedValue(true);
    TestBed.inject(HttpClient).get('/api/candidates/9').subscribe({ error: () => undefined });
    http.expectOne('/api/candidates/9').flush({}, { status: 401, statusText: 'Unauthorized' });
    expect(auth.signedIn()).toBe(false);
    const target = navigate.mock.calls[0][0] as UrlTree;
    expect(target.toString()).toBe('/sign-in?next=%2F');
  });

  it('a wrong password on /auth/login is not a session that ended', () => {
    const router = TestBed.inject(Router);
    const navigate = vi.spyOn(router, 'navigateByUrl');
    auth.signIn('a@b.tn', 'nope').subscribe({ error: () => undefined });
    http.expectOne('/api/auth/login').flush({}, { status: 401, statusText: 'Unauthorized' });
    expect(navigate).not.toHaveBeenCalled();
  });

  describe('guards', () => {
    const seg = (...paths: string[]) => paths.map((p) => new UrlSegment(p, {}));
    const run = (guard: typeof signedInGuard, segments: UrlSegment[]) =>
      TestBed.runInInjectionContext(() => guard({} as Route, segments, {} as never)) as boolean | UrlTree;

    it('send a signed-out person to sign in, with the page to come back to', async () => {
      await restoreAs(null);
      expect(run(signedInGuard, seg('matches')).toString()).toBe('/sign-in?next=%2Fmatches');
      expect(run(adminGuard, seg('admin')).toString()).toBe('/sign-in?next=%2Fadmin');
      expect(run(guestGuard, [])).toBe(true);
    });

    it('keep the lab for admin accounts', async () => {
      await restoreAs(USER, []);
      expect(run(signedInGuard, seg('matches'))).toBe(true);
      expect(run(adminGuard, seg('admin')).toString()).toBe('/');
      expect(run(guestGuard, []).toString()).toBe('/');
    });

    it('open the lab to an admin', async () => {
      await restoreAs(ADMIN, []);
      expect(run(adminGuard, seg('admin'))).toBe(true);
    });
  });

  it('only follows `next` to a page of this app', () => {
    expect(safeNext('/matches')).toBe('/matches');
    expect(safeNext('/admin/compare?cv=3')).toBe('/admin/compare?cv=3');
    expect(safeNext('https://evil.example')).toBeNull();
    expect(safeNext('//evil.example')).toBeNull();
    expect(safeNext('/sign-in')).toBeNull();
    expect(safeNext(undefined)).toBeNull();
  });
});
