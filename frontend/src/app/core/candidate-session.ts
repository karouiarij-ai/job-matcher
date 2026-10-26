import { Injectable, computed, signal } from '@angular/core';

/** Where the id was kept before accounts existed; removed on start-up. */
const LEGACY_KEY = 'khedma.candidateId';

/**
 * Which CV of the signed-in account the pages work on.
 *
 * AuthService sets it from the account (GET /candidates) when the app starts
 * and after signing in; the upload page sets it to the new CV. It lives in
 * memory only: the server, not the browser, says which CVs are the account's.
 */
@Injectable({ providedIn: 'root' })
export class CandidateSession {
  private readonly stored = signal<number | null>(null);
  readonly id = this.stored.asReadonly();
  readonly hasCv = computed(() => this.stored() !== null);

  constructor() {
    try {
      localStorage.removeItem(LEGACY_KEY);
    } catch {
      // Storage blocked: nothing was stored either.
    }
  }

  remember(id: number): void {
    this.stored.set(id);
  }

  forget(): void {
    this.stored.set(null);
  }
}
