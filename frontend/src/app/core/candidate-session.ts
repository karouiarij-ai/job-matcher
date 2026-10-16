import { Injectable, computed, signal } from '@angular/core';

const KEY = 'khedma.candidateId';

/**
 * Which uploaded CV this browser belongs to.
 *
 * There are no user accounts: the id returned by the upload is remembered in
 * localStorage, so a candidate who comes back finds their profile and deck.
 * "Use another CV" forgets it.
 */
@Injectable({ providedIn: 'root' })
export class CandidateSession {
  private readonly stored = signal<number | null>(read());
  readonly id = this.stored.asReadonly();
  readonly hasCv = computed(() => this.stored() !== null);

  remember(id: number): void {
    this.stored.set(id);
    try {
      localStorage.setItem(KEY, String(id));
    } catch {
      // Storage blocked: the id lasts until the page reloads.
    }
  }

  forget(): void {
    this.stored.set(null);
    try {
      localStorage.removeItem(KEY);
    } catch {
      // Nothing stored.
    }
  }
}

function read(): number | null {
  try {
    const value = Number(localStorage.getItem(KEY));
    return Number.isInteger(value) && value > 0 ? value : null;
  } catch {
    return null;
  }
}
