import { DOCUMENT } from '@angular/common';
import { Injectable, effect, inject, signal } from '@angular/core';

export type ThemeMode = 'system' | 'light' | 'dark';
const KEY = 'khedma.theme';
const ORDER: ThemeMode[] = ['system', 'light', 'dark'];
/** The page background (surface) of each theme, for the browser and installed-app bars. */
const BAR = { light: '#f9f9ff', dark: '#0d131f' } as const;

/**
 * Light, dark, or the operating system's setting.
 *
 * The Material theme and the app's own colors are written with CSS
 * light-dark(), so switching only sets color-scheme on <html>: no second
 * stylesheet, no repaint of each component by Angular.
 */
@Injectable({ providedIn: 'root' })
export class ThemeService {
  private readonly doc = inject(DOCUMENT);
  private readonly root = this.doc.documentElement;
  readonly mode = signal<ThemeMode>(read());

  constructor() {
    effect(() => {
      const mode = this.mode();
      this.root.style.colorScheme = mode === 'system' ? 'light dark' : mode;
      write(mode);
      // The bar color follows the theme chosen in the app, not only the system's.
      this.doc.querySelectorAll<HTMLMetaElement>('meta[name="theme-color"]').forEach((meta) => {
        const scheme = meta.media.includes('dark') ? 'dark' : 'light';
        meta.content = BAR[mode === 'system' ? scheme : mode];
      });
    });
  }

  /** System, then light, then dark. */
  cycle(): void {
    this.mode.update((m) => ORDER[(ORDER.indexOf(m) + 1) % ORDER.length]);
  }
}

function read(): ThemeMode {
  try {
    const value = localStorage.getItem(KEY) as ThemeMode | null;
    return value && ORDER.includes(value) ? value : 'system';
  } catch {
    return 'system';
  }
}

function write(mode: ThemeMode): void {
  try {
    localStorage.setItem(KEY, mode);
  } catch {
    // Storage blocked: the choice lasts until the page reloads.
  }
}
