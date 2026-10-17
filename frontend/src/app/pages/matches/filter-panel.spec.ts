import { TestBed } from '@angular/core/testing';
import { MAT_DIALOG_DATA, MatDialogRef } from '@angular/material/dialog';
import { vi } from 'vitest';

import { FacetsOut } from '../../core/api/models';
import { DeckFilters, NO_FILTERS } from './deck-filters';
import { FilterPanel, TOP_CITIES, fold } from './filter-panel';

const CITIES = ['Tunis', 'Ariana', 'Sfax', 'Sousse', 'Ben Arous', 'Nabeul', 'Monastir', 'Bizerte', 'Manouba',
  'Gabès', 'Kairouan', 'Mahdia', 'Béja', 'Médenine'];

const FACETS: FacetsOut = {
  cities: CITIES.map((value, i) => ({ value, count: 300 - i * 20 })),
  contract_types: [{ value: 'CDI', count: 500 }, { value: 'CDD', count: 200 }, { value: 'SIVP', count: 80 }],
};

describe('Filter panel', () => {
  let close: ReturnType<typeof vi.fn>;

  function open(value: DeckFilters = NO_FILTERS) {
    close = vi.fn();
    TestBed.configureTestingModule({
      imports: [FilterPanel],
      providers: [
        { provide: MAT_DIALOG_DATA, useValue: { facets: FACETS, value } },
        { provide: MatDialogRef, useValue: { close } },
      ],
    });
    const fixture = TestBed.createComponent(FilterPanel);
    fixture.detectChanges();
    return { fixture, panel: fixture.componentInstance as any, el: fixture.nativeElement as HTMLElement };
  }

  it('lists the most frequent cities first, with the rest behind "Show all"', () => {
    const { panel, el } = open();
    expect(panel.cityOptions().length).toBe(TOP_CITIES);
    expect(el.textContent).toContain(`Show all cities (${CITIES.length - TOP_CITIES} more)`);
    panel.showAll.set(true);
    expect(panel.cityOptions().length).toBe(CITIES.length);
  });

  it('keeps a picked city visible even when it is not among the most frequent', () => {
    const { panel } = open({ ...NO_FILTERS, cities: ['Médenine'] });
    expect(panel.cityOptions().map((c: { value: string }) => c.value)).toContain('Médenine');
  });

  it('finds cities without typing accents', () => {
    const { panel } = open();
    panel.query.set('gabes');
    expect(panel.cityOptions().map((c: { value: string }) => c.value)).toEqual(['Gabès']);
    expect(fold('Béja')).toBe('beja');
  });

  it('applies the draft only on "Show matches", and the minimum on the card scale', () => {
    const { panel } = open();
    panel.toggleCity('Tunis', true);
    panel.toggleCity('tunis', true);   // same city, other case: still one filter
    panel.toggleContract('CDI', true);
    panel.minScore.set(45);
    expect(close).not.toHaveBeenCalled();
    panel.apply();
    expect(close).toHaveBeenCalledWith({ cities: ['Tunis'], contracts: ['CDI'], minScore: 45 });
  });

  it('clears every filter of the draft', () => {
    const { panel } = open({ cities: ['Sfax'], contracts: ['CDD'], minScore: 60 });
    expect(panel.count()).toBe(3);
    panel.clear();
    expect(panel.draft()).toEqual(NO_FILTERS);
  });

  it('labels the minimum in words for screen readers', () => {
    const { panel } = open();
    expect(panel.minLabel()).toBe('Any score');
    panel.minScore.set(50);
    expect(panel.minLabel()).toBe('At least 50 / 100');
  });
});
