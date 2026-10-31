import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { Router, provideRouter } from '@angular/router';
import { vi } from 'vitest';

import { AuthPage, AuthMode, landing } from './auth-page';

const USER = { id: 3, email: 'a@b.tn', role: 'candidate', language: null, created_at: '' };

describe('Sign-in page', () => {
  let http: HttpTestingController;
  let navigate: ReturnType<typeof vi.fn>;

  function open(mode: AuthMode, next?: string) {
    TestBed.configureTestingModule({
      imports: [AuthPage],
      providers: [provideRouter([]), provideHttpClient(), provideHttpClientTesting()],
    });
    http = TestBed.inject(HttpTestingController);
    navigate = vi.spyOn(TestBed.inject(Router), 'navigateByUrl').mockResolvedValue(true) as any;
    const fixture = TestBed.createComponent(AuthPage);
    fixture.componentRef.setInput('mode', mode);
    if (next) fixture.componentRef.setInput('next', next);
    fixture.detectChanges();
    const page = fixture.componentInstance as any;
    const el = fixture.nativeElement as HTMLElement;
    const submit = async (email: string, password: string) => {
      page.email = email;
      page.password = password;
      page.submit();
      fixture.detectChanges();
      await fixture.whenStable();
      fixture.detectChanges();
    };
    return { fixture, page, el, submit };
  }

  afterEach(() => http.verify());

  it('checks the fields before calling the API', async () => {
    const { el, submit } = open('sign-up');
    await submit('not-an-email', 'short');
    expect(el.textContent).toContain('Enter a valid email address');
    expect(el.textContent).toContain('Use at least 8 characters');
    http.expectNone('/api/auth/register');
  });

  it('creates the account and goes to the upload page when there is no CV yet', async () => {
    const { submit } = open('sign-up');
    await submit(' a@b.tn ', 'long enough');
    const req = http.expectOne('/api/auth/register');
    expect(req.request.body).toEqual({ email: 'a@b.tn', password: 'long enough', language: 'en' });  // the language the page was shown in
    req.flush(USER);
    http.expectOne('/api/candidates').flush([]);
    expect(navigate).toHaveBeenCalledWith('/upload');
  });

  it('signs in and goes back to the page asked for', async () => {
    const { submit } = open('sign-in', '/saved');
    await submit('a@b.tn', 'whatever');
    http.expectOne('/api/auth/login').flush(USER);
    http.expectOne('/api/candidates').flush([{ id: 9, status: 'ready' }]);
    expect(navigate).toHaveBeenCalledWith('/saved');
  });

  it('opens the upload page first when the page asked for needs a CV', () => {
    expect(landing('/matches', false)).toBe('/upload');
    expect(landing('/saved', false)).toBe('/upload');
    expect(landing('/admin', false)).toBe('/admin');
    expect(landing(null, false)).toBe('/upload');
    expect(landing('/matches', true)).toBe('/matches');
    expect(landing(null, true)).toBe('/matches');
  });

  it('ignores a `next` that leaves the app', async () => {
    const { submit } = open('sign-in', 'https://evil.example');
    await submit('a@b.tn', 'whatever');
    http.expectOne('/api/auth/login').flush(USER);
    http.expectOne('/api/candidates').flush([{ id: 9, status: 'ready' }]);
    expect(navigate).toHaveBeenCalledWith('/matches');
  });

  it('says why signing in failed, and clears the password', async () => {
    const { el, page, submit, fixture } = open('sign-in');
    await submit('a@b.tn', 'wrong');
    http.expectOne('/api/auth/login').flush({ detail: 'Wrong email or password' }, { status: 401, statusText: 'x' });
    fixture.detectChanges();
    expect(el.querySelector('[role="alert"]')!.textContent).toContain('Wrong email or password.');
    expect(page.password).toBe('');
    // One message only: the emptied password field does not add its own.
    expect(el.querySelectorAll('[role="alert"]').length).toBe(1);
    expect(el.textContent).not.toContain('Enter your password');
    expect(el.querySelector('.mat-form-field-invalid')).toBeNull();
  });

  it('points to sign-in when the address already has an account', async () => {
    const { el, submit, fixture } = open('sign-up');
    await submit('a@b.tn', 'long enough');
    http.expectOne('/api/auth/register').flush({ detail: 'x' }, { status: 409, statusText: 'Conflict' });
    fixture.detectChanges();
    expect(el.textContent).toContain('An account already uses this email. Sign in instead.');
  });
});
