import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { ApplicationConfig, provideBrowserGlobalErrorListeners } from '@angular/core';
import { provideRouter, withComponentInputBinding } from '@angular/router';

import { routes } from './app.routes';
import { adminTokenInterceptor } from './core/admin-session';

export const appConfig: ApplicationConfig = {
  providers: [
    provideBrowserGlobalErrorListeners(),
    // Route data (e.g. a page heading) and parameters arrive as component inputs.
    provideRouter(routes, withComponentInputBinding()),
    // XMLHttpRequest backend (no withFetch()): fetch cannot report upload
    // progress, and the CV upload shows it.
    provideHttpClient(withInterceptors([adminTokenInterceptor])),
  ],
};
