import { provideHttpClient, withInterceptors } from '@angular/common/http';
import {
  ApplicationConfig,
  inject,
  isDevMode,
  provideAppInitializer,
  provideBrowserGlobalErrorListeners,
} from '@angular/core';
import { provideRouter, withComponentInputBinding } from '@angular/router';
import { provideServiceWorker } from '@angular/service-worker';

import { routes } from './app.routes';
import { AuthService, sessionExpiredInterceptor } from './core/auth';
import { noAnswerInterceptor } from './core/pwa';

export const appConfig: ApplicationConfig = {
  providers: [
    provideBrowserGlobalErrorListeners(),
    // Route data (e.g. a page heading) and parameters arrive as component inputs.
    provideRouter(routes, withComponentInputBinding()),
    // XMLHttpRequest backend (no withFetch()): fetch cannot report upload
    // progress, and the CV upload shows it. The session cookie is same-origin
    // (the dev server and the reverse proxy serve the API under /api), so the
    // browser sends it without withCredentials.
    provideHttpClient(withInterceptors([sessionExpiredInterceptor, noAnswerInterceptor])),
    // Who is signed in is known before the first page opens, so the guards
    // and the header never show a signed-out state to a signed-in person.
    provideAppInitializer(() => inject(AuthService).restore()),
    // Installable app: the service worker keeps the app (not the API) for
    // offline starts. Production builds only; registered once the app is
    // stable, so it never competes with the first page for the network.
    provideServiceWorker('ngsw-worker.js', {
      enabled: !isDevMode(),
      registrationStrategy: 'registerWhenStable:30000',
    }),
  ],
};
