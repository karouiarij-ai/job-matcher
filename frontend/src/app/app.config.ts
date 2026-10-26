import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { ApplicationConfig, inject, provideAppInitializer, provideBrowserGlobalErrorListeners } from '@angular/core';
import { provideRouter, withComponentInputBinding } from '@angular/router';

import { routes } from './app.routes';
import { AuthService, sessionExpiredInterceptor } from './core/auth';

export const appConfig: ApplicationConfig = {
  providers: [
    provideBrowserGlobalErrorListeners(),
    // Route data (e.g. a page heading) and parameters arrive as component inputs.
    provideRouter(routes, withComponentInputBinding()),
    // XMLHttpRequest backend (no withFetch()): fetch cannot report upload
    // progress, and the CV upload shows it. The session cookie is same-origin
    // (the dev server and the reverse proxy serve the API under /api), so the
    // browser sends it without withCredentials.
    provideHttpClient(withInterceptors([sessionExpiredInterceptor])),
    // Who is signed in is known before the first page opens, so the guards
    // and the header never show a signed-out state to a signed-in person.
    provideAppInitializer(() => inject(AuthService).restore()),
  ],
};
