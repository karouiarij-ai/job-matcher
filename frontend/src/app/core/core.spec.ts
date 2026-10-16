import { HttpClient, provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { AdminSession, adminTokenInterceptor } from './admin-session';
import { AdminApi } from './api/admin-api';
import { CandidateApi } from './api/api';
import { toParams } from './api/params';
import { CandidateSession } from './candidate-session';
import { ThemeService } from './theme';

describe('toParams', () => {
  it('repeats list values and drops empty ones, like FastAPI expects', () => {
    const params = toParams({ k: 10, city: ['Tunis', 'Ariana'], contract: [], min_score: null, x: '' });
    expect(params.toString()).toBe('k=10&city=Tunis&city=Ariana');
  });
});

describe('admin token', () => {
  let http: HttpTestingController;

  beforeEach(() => {
    sessionStorage.clear();
    TestBed.configureTestingModule({
      providers: [
        provideHttpClient(withInterceptors([adminTokenInterceptor])),
        provideHttpClientTesting(),
      ],
    });
    http = TestBed.inject(HttpTestingController);
  });

  afterEach(() => http.verify());

  it('is sent to the admin routes only', () => {
    TestBed.inject(AdminSession).open('s3cret');
    TestBed.inject(AdminApi).config().subscribe();
    TestBed.inject(CandidateApi).facets().subscribe();
    expect(http.expectOne('/api/admin/config').request.headers.get('X-Admin-Token')).toBe('s3cret');
    expect(http.expectOne('/api/offers/facets').request.headers.has('X-Admin-Token')).toBe(false);
  });

  it('is not sent before sign-in, and a token being checked wins over the stored one', () => {
    const api = TestBed.inject(AdminApi);
    api.config().subscribe();
    expect(http.expectOne('/api/admin/config').request.headers.has('X-Admin-Token')).toBe(false);
    TestBed.inject(AdminSession).open('old');
    api.checkToken('new').subscribe();
    expect(http.expectOne('/api/admin/config').request.headers.get('X-Admin-Token')).toBe('new');
  });

  it('lasts for the tab only and is forgotten on leaving the lab', () => {
    const session = TestBed.inject(AdminSession);
    session.open('s3cret');
    expect(sessionStorage.getItem('khedma.adminToken')).toBe('s3cret');
    session.close();
    expect(session.active()).toBe(false);
    expect(sessionStorage.getItem('khedma.adminToken')).toBeNull();
    TestBed.inject(HttpClient);   // keeps the interceptor providers in use
  });
});

describe('candidate session', () => {
  beforeEach(() => localStorage.clear());

  it('remembers the uploaded CV across visits', () => {
    TestBed.inject(CandidateSession).remember(71);
    expect(localStorage.getItem('khedma.candidateId')).toBe('71');
    TestBed.resetTestingModule();
    expect(TestBed.inject(CandidateSession).id()).toBe(71);
  });

  it('ignores a corrupted stored id', () => {
    localStorage.setItem('khedma.candidateId', 'abc');
    expect(TestBed.inject(CandidateSession).hasCv()).toBe(false);
  });
});

describe('theme', () => {
  beforeEach(() => localStorage.clear());

  it('cycles system, light, dark and sets color-scheme on <html>', () => {
    const theme = TestBed.inject(ThemeService);
    TestBed.tick();
    expect(document.documentElement.style.colorScheme).toBe('light dark');
    theme.cycle();
    TestBed.tick();
    expect(document.documentElement.style.colorScheme).toBe('light');
    theme.cycle();
    TestBed.tick();
    expect(document.documentElement.style.colorScheme).toBe('dark');
    expect(localStorage.getItem('khedma.theme')).toBe('dark');
    theme.cycle();
    expect(theme.mode()).toBe('system');
  });
});
