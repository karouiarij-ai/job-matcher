import { HttpClient, HttpHeaders } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';

import { API } from './api';
import {
  AdminConfigOut,
  CandidateDetail,
  CandidateSummary,
  LabQuery,
  LabRecommendationsOut,
  ReactionsOut,
  RefreshRunsOut,
} from './models';
import { toParams } from './params';

/** The admin routes. The token is added to every request by adminTokenInterceptor. */
@Injectable({ providedIn: 'root' })
export class AdminApi {
  private readonly http = inject(HttpClient);

  config(): Observable<AdminConfigOut> {
    return this.http.get<AdminConfigOut>(`${API}/admin/config`);
  }

  /** Check a token before keeping it: the same call, with this token instead of the stored one. */
  checkToken(token: string): Observable<AdminConfigOut> {
    return this.http.get<AdminConfigOut>(`${API}/admin/config`, {
      headers: new HttpHeaders({ 'X-Admin-Token': token }),
    });
  }

  candidates(source?: 'test_set' | 'upload'): Observable<CandidateSummary[]> {
    return this.http.get<CandidateSummary[]>(`${API}/admin/candidates`, {
      params: toParams({ source }),
    });
  }

  candidate(id: number): Observable<CandidateDetail> {
    return this.http.get<CandidateDetail>(`${API}/admin/candidates/${id}`);
  }

  /** A ranking with any configuration; for a test-set CV, with its labels and metrics. */
  recommendations(id: number, query: LabQuery): Observable<LabRecommendationsOut> {
    return this.http.get<LabRecommendationsOut>(`${API}/admin/candidates/${id}/recommendations`, {
      params: toParams(query),
    });
  }

  /** Like, dismiss and save rates per ranking configuration. */
  reactions(): Observable<ReactionsOut> {
    return this.http.get<ReactionsOut>(`${API}/admin/reactions`);
  }

  /** The latest catalogue refreshes, the daily schedule and the page success rate. */
  refreshRuns(limit = 30): Observable<RefreshRunsOut> {
    return this.http.get<RefreshRunsOut>(`${API}/admin/refresh-runs`, { params: toParams({ limit }) });
  }
}
