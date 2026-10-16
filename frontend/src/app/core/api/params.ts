import { HttpParams } from '@angular/common/http';

/**
 * Query parameters in FastAPI's format: lists are repeated keys
 * (?city=Tunis&city=Ariana); null, undefined and empty strings are left out,
 * so the API applies its own defaults.
 */
export function toParams(query: object): HttpParams {
  let params = new HttpParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === null || value === undefined || value === '') continue;
    for (const item of Array.isArray(value) ? value : [value]) {
      params = params.append(key, String(item));
    }
  }
  return params;
}
