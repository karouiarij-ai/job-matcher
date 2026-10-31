import { HttpErrorResponse } from '@angular/common/http';

import { t } from '../i18n/language';

/**
 * What to tell a candidate when a request fails, in their words rather than
 * the system's: no mention of the API, FastAPI or uvicorn (the lab keeps
 * those hints, its users run the server). Status 0 means the browser never
 * got an answer: the connection, or the server is down.
 */
export function problemText(err: unknown): string {
  if (err instanceof HttpErrorResponse && err.status === 0) {
    return t('common.problem.unreachable');
  }
  return t('common.problem.server');
}
