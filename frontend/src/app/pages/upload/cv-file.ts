import { HttpErrorResponse } from '@angular/common/http';

import { ProcessingStage } from '../../core/api/models';
import { formatNumber, t } from '../../core/i18n/language';

/** Same limits as the API (backend/app/uploads.py), checked before sending. */
export const MAX_BYTES = 5 * 1024 * 1024;
export const ACCEPT = '.pdf,.docx';

/** Why a file cannot be sent, or null if it can. */
export function fileProblem(file: File): string | null {
  const name = file.name.toLowerCase();
  if (!name.endsWith('.pdf') && !name.endsWith('.docx')) {
    return t('upload.errors.format');
  }
  if (file.size > MAX_BYTES) {
    return t('upload.errors.tooBigSize', { size: formatNumber(file.size / 2 ** 20, { maximumFractionDigits: 1 }) });
  }
  if (file.size === 0) {
    return t('upload.errors.empty');
  }
  return null;
}

/** What to tell the candidate when the upload request itself fails. */
export function uploadErrorMessage(err: HttpErrorResponse): string {
  switch (err.status) {
    case 0:
      return t('common.problem.unreachable');
    case 413:
      return t('upload.errors.tooBig');
    case 415:
      return t('upload.errors.notReal');
    default:
      return t('upload.errors.failed', { status: err.status });
  }
}

/** What to tell the candidate when the parsing failed (the API's error field). */
export function parsingErrorMessage(error: string | null): string {
  if (!error) return t('upload.errors.unreadable');
  if (error.includes('Ollama')) {
    // A server-side fault the candidate cannot fix: the lab shows the details.
    return t('upload.errors.parserDown');
  }
  if (error.startsWith('interrupted')) {
    return t('upload.errors.interrupted');
  }
  if (error.includes('nothing to embed')) {
    return t('upload.errors.nothing');
  }
  return t('upload.errors.unreadableHint');
}

/** label and detail are translation keys. */
export interface StageStep {
  stage: ProcessingStage;
  label: string;
  detail: string;
}

/** The steps of the background task, in order (backend/app/uploads.py). */
export const STEPS: StageStep[] = [
  { stage: 'reading', label: 'upload.steps.reading', detail: 'upload.steps.readingDetail' },
  { stage: 'understanding', label: 'upload.steps.understanding', detail: 'upload.steps.understandingDetail' },
  { stage: 'embedding', label: 'upload.steps.embedding', detail: 'upload.steps.embeddingDetail' },
];

/** -1 while queued, then the index of the current step in STEPS. */
export function stepIndex(stage: ProcessingStage | null): number {
  return stage === null || stage === 'queued' ? -1 : STEPS.findIndex((s) => s.stage === stage);
}
