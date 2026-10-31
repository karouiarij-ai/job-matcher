import { DOCUMENT } from '@angular/common';
import { HttpErrorResponse, HttpInterceptorFn } from '@angular/common/http';
import { DestroyRef, Injectable, inject, signal } from '@angular/core';
import { MatSnackBar } from '@angular/material/snack-bar';
import { SwUpdate, VersionReadyEvent } from '@angular/service-worker';
import { catchError, filter, throwError } from 'rxjs';

import { t } from './i18n/language';

/** While offline, how often the server is asked again. */
const RECHECK_MS = 5000;

/** The event Chrome and Edge fire when the app can be installed (not in the DOM typings). */
interface InstallPromptEvent extends Event {
  prompt(): Promise<void>;
  userChoice: Promise<{ outcome: 'accepted' | 'dismissed' }>;
}

/**
 * Khedma as an installed app (PWA).
 *
 * - online: whether the server can be reached. The service worker keeps the
 *   app itself (HTML, scripts, styles, fonts, icons), so an installed app
 *   opens without a network; the shell then shows an offline screen instead
 *   of pages whose data cannot load. The API is never cached: matches and
 *   profiles are personal and change every day.
 *   navigator.onLine alone is not enough: a phone on a Wi-Fi without internet
 *   says it is online. So when a request gets no answer at all, a small file
 *   is fetched past the cache: if that fails too, the device is offline, and
 *   it is asked again every few seconds. (A server that answers but whose API
 *   is down is not "offline": pages show their own error for that.)
 * - canInstall / install(): the browser's install prompt, kept for the
 *   "Install the app" buttons instead of the browser's own banner.
 * - A new version deployed while the app is open is announced with a
 *   "Reload" action, instead of switching code under the person's feet.
 */
@Injectable({ providedIn: 'root' })
export class PwaService {
  private readonly window = inject(DOCUMENT).defaultView;
  /** Absent where the worker is not provided (unit tests). */
  private readonly updates = inject(SwUpdate, { optional: true });
  private readonly snack = inject(MatSnackBar);

  private promptEvent: InstallPromptEvent | null = null;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private probing = false;

  readonly online = signal(this.window?.navigator.onLine ?? true);
  readonly canInstall = signal(false);
  /** Opened from the home screen, in its own window. */
  readonly installed = signal(this.window?.matchMedia?.('(display-mode: standalone)').matches ?? false);

  constructor() {
    const win = this.window;
    if (!win) return;

    const setOnline = () => (win.navigator.onLine ? void this.probe() : this.goOffline());
    const keepPrompt = (e: Event) => {
      e.preventDefault();
      this.promptEvent = e as InstallPromptEvent;
      this.canInstall.set(true);
    };
    const wasInstalled = () => {
      this.promptEvent = null;
      this.canInstall.set(false);
    };
    win.addEventListener('online', setOnline);
    win.addEventListener('offline', setOnline);
    win.addEventListener('beforeinstallprompt', keepPrompt);
    win.addEventListener('appinstalled', wasInstalled);
    inject(DestroyRef).onDestroy(() => {
      if (this.timer) clearTimeout(this.timer);
      win.removeEventListener('online', setOnline);
      win.removeEventListener('offline', setOnline);
      win.removeEventListener('beforeinstallprompt', keepPrompt);
      win.removeEventListener('appinstalled', wasInstalled);
    });

    const updates = this.updates;
    if (updates?.isEnabled) {
      updates.versionUpdates
        .pipe(filter((e): e is VersionReadyEvent => e.type === 'VERSION_READY'))
        .subscribe(() => {
          this.snack
            .open(t('common.update.ready'), t('common.update.reload'), { duration: 0 })
            .onAction()
            .subscribe(() => win.location.reload());
        });
      // The cached app no longer matches the server (cleared cache, failed update): start fresh.
      updates.unrecoverable.subscribe(() => win.location.reload());
    }
  }

  /** Shows the browser's install dialog; true when the person accepted. */
  async install(): Promise<boolean> {
    const event = this.promptEvent;
    if (!event) return false;
    this.promptEvent = null;
    this.canInstall.set(false);
    await event.prompt();
    const { outcome } = await event.userChoice;
    return outcome === 'accepted';
  }

  /** The offline screen's "Try again". */
  recheck(): void {
    void this.probe();
  }

  /** A request got no answer at all (status 0): find out whether the device is offline. */
  reportNoAnswer(): void {
    if (this.window?.navigator.onLine === false) this.goOffline();
    else void this.probe();
  }

  /** Asks the web server for a tiny file, past the service worker and the HTTP cache. */
  private async probe(): Promise<void> {
    const win = this.window;
    if (!win || this.probing) return;
    this.probing = true;
    try {
      const res = await win.fetch(`/favicon.ico?ngsw-bypass=1&t=${Date.now()}`, { cache: 'no-store' });
      this.online.set(res.ok || res.status < 500);
    } catch {
      this.online.set(false);
    } finally {
      this.probing = false;
    }
    if (!this.online()) this.schedule();
  }

  private goOffline(): void {
    this.online.set(false);
    this.schedule();
  }

  private schedule(): void {
    if (this.timer) clearTimeout(this.timer);
    this.timer = setTimeout(() => {
      this.timer = null;
      void this.probe();
    }, RECHECK_MS);
  }
}

/**
 * No answer from the server: the browser could not connect (status 0), or the
 * service worker, offline, answered for it (504 Gateway Timeout). A 504 from
 * a real gateway looks the same; the probe tells the two apart.
 */
export function isNoAnswer(err: unknown): boolean {
  return err instanceof HttpErrorResponse && (err.status === 0 || err.status === 504);
}

/** Tells PwaService when an API request got no answer, so it can check for a lost network. */
export const noAnswerInterceptor: HttpInterceptorFn = (req, next) => {
  const pwa = inject(PwaService);
  return next(req).pipe(
    catchError((err: unknown) => {
      if (isNoAnswer(err)) pwa.reportNoAnswer();
      return throwError(() => err);
    }),
  );
};
