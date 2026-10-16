import { HttpClient } from '@angular/common/http';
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

  /** Upload a CV; it is parsed in the background (poll candidate() until ready). */
  upload(file: File): Observable<CandidateSummary> {
    const form = new FormData();
    form.append('file', file);
    return this.http.post<CandidateSummary>(`${API}/candidates`, form);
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

  saved(id: number): Observable<SavedOfferOut[]> {
    return this.http.get<SavedOfferOut[]>(`${API}/candidates/${id}/saved`);
  }

  facets(): Observable<FacetsOut> {
    return this.http.get<FacetsOut>(`${API}/offers/facets`);
  }
}
