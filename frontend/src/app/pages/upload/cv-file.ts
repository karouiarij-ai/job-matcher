import { HttpErrorResponse } from '@angular/common/http';

import { ProcessingStage } from '../../core/api/models';

/** Same limits as the API (backend/app/uploads.py), checked before sending. */
export const MAX_BYTES = 5 * 1024 * 1024;
export const ACCEPT = '.pdf,.docx';

/** Why a file cannot be sent, or null if it can. */
export function fileProblem(file: File): string | null {
  const name = file.name.toLowerCase();
  if (!name.endsWith('.pdf') && !name.endsWith('.docx')) {
    return 'Choose a PDF or a Word (.docx) file.';
  }
  if (file.size > MAX_BYTES) {
    return `This file is ${(file.size / 2 ** 20).toFixed(1)} MB. The limit is 5 MB.`;
  }
  if (file.size === 0) {
    return 'This file is empty.';
  }
  return null;
}

/** What to tell the candidate when the upload request itself fails. */
export function uploadErrorMessage(err: HttpErrorResponse): string {
  switch (err.status) {
    case 0:
      return 'Khedma could not be reached. Check your internet connection, then try again.';
    case 413:
      return 'This file is larger than 5 MB.';
    case 415:
      return 'This file is not a real PDF or Word document. Export your CV again and retry.';
    default:
      return `The upload failed (error ${err.status}). Try again.`;
  }
}

/** What to tell the candidate when the parsing failed (the API's error field). */
export function parsingErrorMessage(error: string | null): string {
  if (!error) return 'Your CV could not be read. Try another file.';
  if (error.includes('Ollama')) {
    // A server-side fault the candidate cannot fix: the lab shows the details.
    return 'The service that reads CVs is not available right now. Try again in a few minutes.';
  }
  if (error.startsWith('interrupted')) {
    return 'The server restarted while your CV was being read. Upload it again.';
  }
  if (error.includes('nothing to embed')) {
    return 'No job title, skills or experience were found in this file. Is it a scanned image? Try a text PDF.';
  }
  return 'Your CV could not be read. Try another file, ideally a PDF exported from Word.';
}

export interface StageStep {
  stage: ProcessingStage;
  label: string;
  detail: string;
}

/** The steps of the background task, in order (backend/app/uploads.py). */
export const STEPS: StageStep[] = [
  { stage: 'reading', label: 'Reading the file',
    detail: 'Text extraction, then your name, email and phone are removed' },
  { stage: 'understanding', label: 'Understanding your CV',
    detail: 'A local language model finds your skills, jobs, degrees and languages' },
  { stage: 'embedding', label: 'Building your profile',
    detail: 'Your profile becomes vectors that can be compared with every offer' },
];

/** -1 while queued, then the index of the current step in STEPS. */
export function stepIndex(stage: ProcessingStage | null): number {
  return stage === null || stage === 'queued' ? -1 : STEPS.findIndex((s) => s.stage === stage);
}
