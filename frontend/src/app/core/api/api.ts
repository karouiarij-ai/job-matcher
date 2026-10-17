import { HttpClient, HttpEvent } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';

import {
  CandidateDetail,
  CandidateSummary,
  DeckQuery,
  FacetsOut,
  FeedbackIn,
  FeedbackOut,
  Health,
  LikedOfferOut,
  ProfileUpdate,
  RecommendationsOut,
  SavedOfferOut,
} from './models';
import { toParams } from './params';

/**
 * Base path of the API. In development, the Angular dev server forwards
 * /api to FastAPI (proxy.conf.json); in deployment a reverse proxy does the
 * same, so the browser only ever talks to one origin and no CORS is needed.
 */
export const API = '/api';

/** The candidate routes: everything the candidate interface may call. */
@Injectable({ providedIn: 'root' })
export class CandidateApi {
  private readonly http = inject(HttpClient);

  health(): Observable<Health> {
    return this.http.get<Health>(`${API}/health`);
  }

  /**
   * Upload a CV, with upload progress events. The CV is then parsed in the
   * background: poll candidate() until its status is 'ready' or 'failed'.
   * The response is 202 for a new file, 200 for a file uploaded before.
   */
  upload(file: File): Observable<HttpEvent<CandidateSummary>> {
    const form = new FormData();
    form.append('file', file);
    return this.http.post<CandidateSummary>(`${API}/candidates`, form, {
      reportProgress: true,
      observe: 'events',
    });
  }

  candidate(id: number): Observable<CandidateDetail> {
    return this.http.get<CandidateDetail>(`${API}/candidates/${id}`);
  }

  updateProfile(id: number, profile: ProfileUpdate): Observable<CandidateDetail> {
    return this.http.put<CandidateDetail>(`${API}/candidates/${id}/profile`, profile);
  }

  recommendations(id: number, query: DeckQuery = {}): Observable<RecommendationsOut> {
    return this.http.get<RecommendationsOut>(`${API}/candidates/${id}/recommendations`, {
      params: toParams(query),
    });
  }

  react(id: number, event: FeedbackIn): Observable<FeedbackOut> {
    return this.http.post<FeedbackOut>(`${API}/candidates/${id}/feedback`, event);
  }

  /** Undo a like, dismiss or save: only the most recent one still in effect (409 otherwise). */
  undo(id: number, eventId: number): Observable<FeedbackOut> {
    return this.http.post<FeedbackOut>(`${API}/candidates/${id}/feedback/${eventId}/undo`, null);
  }

  liked(id: number): Observable<LikedOfferOut[]> {
    return this.http.get<LikedOfferOut[]>(`${API}/candidates/${id}/liked`);
  }

  saved(id: number): Observable<SavedOfferOut[]> {
    return this.http.get<SavedOfferOut[]>(`${API}/candidates/${id}/saved`);
  }

  facets(): Observable<FacetsOut> {
    return this.http.get<FacetsOut>(`${API}/offers/facets`);
  }
}
