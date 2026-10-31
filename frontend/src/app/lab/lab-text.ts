import { HttpErrorResponse } from '@angular/common/http';

import { formatNumber, t } from '../core/i18n/language';

/** The model aliases of ml/embeddings.py that have a readable name (lab.models.<alias>). */
const MODELS = ['main', 'baseline', 'mpnet', 'e5'];

/** "Multilingual MiniLM" for "main", in the interface language; an unknown alias as is. */
export function modelLabel(alias: string): string {
  return MODELS.includes(alias) ? t(`lab.models.${alias}`) : alias;
}

/** A share as a whole percent: "42 %" (French and English alike in the lab). */
export function percent(value: number, digits = 0): string {
  return `${formatNumber(value * 100, { minimumFractionDigits: digits, maximumFractionDigits: digits })} %`;
}

/**
 * Why a lab request failed. Unlike the candidate pages, the lab names the
 * server and how to start it: its users run the system. `withDetail` passes
 * the API's own message through (in English, as the API writes it).
 */
export function labError(err: HttpErrorResponse, withDetail = false): string {
  if (err.status === 401) return t('lab.errors.session');
  if (err.status === 403) return t('lab.errors.forbidden');
  if (err.status === 0) return t('lab.errors.noApi');
  const detail = withDetail && typeof err.error?.detail === 'string' ? err.error.detail : null;
  return detail ?? t('lab.errors.status', { status: err.status });
}
