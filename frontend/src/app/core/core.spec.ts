import { TestBed } from '@angular/core/testing';

import { toParams } from './api/params';
import { ThemeService } from './theme';

describe('toParams', () => {
  it('repeats list values and drops empty ones, like FastAPI expects', () => {
    const params = toParams({ k: 10, city: ['Tunis', 'Ariana'], contract: [], min_score: null, x: '' });
    expect(params.toString()).toBe('k=10&city=Tunis&city=Ariana');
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
