import { HttpInterceptorFn } from '@angular/common/http';
import { Injectable, computed, inject, signal } from '@angular/core';
import { CanMatchFn, Router } from '@angular/router';

import { API } from './api/api';

const KEY = 'khedma.adminToken';

/**
 * The admin token for this browser tab.
 *
 * It is kept in sessionStorage, not localStorage: it is forgotten when the
 * tab closes, so a laptop left open after a demo does not stay in admin mode.
 */
@Injectable({ providedIn: 'root' })
export class AdminSession {
  private readonly stored = signal<string | null>(read());
  readonly token = this.stored.asReadonly();
  readonly active = computed(() => !!this.stored());

  open(token: string): void {
    this.stored.set(token);
    write(token);
  }

  close(): void {
    this.stored.set(null);
    write(null);
  }
}

/** Adds X-Admin-Token to admin requests only: candidate requests never carry it. */
export const adminTokenInterceptor: HttpInterceptorFn = (req, next) => {
  const token = inject(AdminSession).token();
  if (!token || !req.url.startsWith(`${API}/admin/`) || req.headers.has('X-Admin-Token')) {
    return next(req);
  }
  return next(req.clone({ setHeaders: { 'X-Admin-Token': token } }));
};

/** Lab pages need a token; without one, the lab opens on its sign-in page. */
export const adminGuard: CanMatchFn = () => {
  const session = inject(AdminSession);
  return session.active() ? true : inject(Router).parseUrl('/admin/sign-in');
};

function read(): string | null {
  try {
    return sessionStorage.getItem(KEY);
  } catch {
    return null;
  }
}

function write(token: string | null): void {
  try {
    if (token) sessionStorage.setItem(KEY, token);
    else sessionStorage.removeItem(KEY);
  } catch {
    // Storage blocked (private mode): the token lives until the page reloads.
  }
}
