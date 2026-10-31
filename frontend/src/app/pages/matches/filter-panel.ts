import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { MatButtonModule } from '@angular/material/button';
import { MatChipsModule } from '@angular/material/chips';
import { MAT_DIALOG_DATA, MatDialogModule, MatDialogRef } from '@angular/material/dialog';
import { MatIconModule } from '@angular/material/icon';
import { MatSliderModule } from '@angular/material/slider';
import { TranslocoPipe } from '@jsverse/transloco';

import { FacetValue, FacetsOut } from '../../core/api/models';
import { t } from '../../core/i18n/language';
import { DeckFilters, MIN_SCORE_MAX, MIN_SCORE_STEP, NO_FILTERS, activeCount, clampScore } from './deck-filters';

export interface FilterPanelData {
  facets: FacetsOut;
  value: DeckFilters;
}

/** Cities shown before "Show all": the most frequent, plus every city already picked. */
export const TOP_CITIES = 12;

/**
 * The filter panel, opened from the deck: a dialog on wide screens, a sheet
 * sliding up from the bottom on phones.
 *
 * Changes are a draft until "Show matches": each change reloads the deck,
 * so applying them one at a time while the candidate is still choosing would
 * rank the catalogue several times for nothing, and lose their place in the
 * deck each time. Cancel (or Escape) keeps the deck as it was.
 */
@Component({
  selector: 'km-filter-panel',
  imports: [MatButtonModule, MatChipsModule, MatDialogModule, MatIconModule, MatSliderModule, TranslocoPipe],
  templateUrl: './filter-panel.html',
  styleUrl: './filter-panel.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class FilterPanel {
  private readonly data = inject<FilterPanelData>(MAT_DIALOG_DATA);
  private readonly ref = inject<MatDialogRef<FilterPanel, DeckFilters>>(MatDialogRef);

  protected readonly minMax = MIN_SCORE_MAX;
  protected readonly minStep = MIN_SCORE_STEP;
  protected readonly contracts = this.data.facets.contract_types;

  protected readonly cities = signal<string[]>([...this.data.value.cities]);
  protected readonly picked = signal<string[]>([...this.data.value.contracts]);
  protected readonly minScore = signal(this.data.value.minScore);
  protected readonly query = signal('');
  protected readonly showAll = signal(false);

  protected readonly draft = computed<DeckFilters>(() => ({
    cities: this.cities(),
    contracts: this.picked(),
    minScore: this.minScore(),
  }));
  protected readonly count = computed(() => activeCount(this.draft()));

  /** The cities to list: matching the search, or the most frequent; picked ones always stay visible. */
  protected readonly cityOptions = computed<FacetValue[]>(() => {
    const all = this.data.facets.cities;
    const q = fold(this.query().trim());
    if (q) return all.filter((c) => fold(c.value).includes(q));
    if (this.showAll()) return all;
    const chosen = new Set(this.cities().map((c) => c.toLowerCase()));
    const top = all.slice(0, TOP_CITIES);
    const extra = all.slice(TOP_CITIES).filter((c) => chosen.has(c.value.toLowerCase()));
    return [...top, ...extra];
  });
  protected readonly hiddenCities = computed(() =>
    this.query().trim() || this.showAll() ? 0 : this.data.facets.cities.length - this.cityOptions().length,
  );

  protected readonly minLabel = computed(() =>
    this.minScore() > 0 ? t('filters.atLeast', { value: this.minScore() }) : t('filters.anyScore'),
  );

  protected hasCity(value: string): boolean {
    return this.cities().some((c) => c.toLowerCase() === value.toLowerCase());
  }

  protected toggleCity(value: string, selected: boolean): void {
    this.cities.update((list) =>
      selected
        ? this.hasCity(value) ? list : [...list, value]
        : list.filter((c) => c.toLowerCase() !== value.toLowerCase()),
    );
  }

  protected toggleContract(value: string, selected: boolean): void {
    this.picked.update((list) =>
      selected ? (list.includes(value) ? list : [...list, value]) : list.filter((c) => c !== value),
    );
  }

  protected search(event: Event): void {
    this.query.set((event.target as HTMLInputElement).value);
  }

  /** Follows the thumb while it moves, so the label is live. */
  protected slide(event: Event): void {
    this.minScore.set(clampScore((event.target as HTMLInputElement).valueAsNumber));
  }

  protected readonly sliderLabel = (value: number) => (value > 0 ? `${value}` : t('filters.any'));

  protected clear(): void {
    this.cities.set([...NO_FILTERS.cities]);
    this.picked.set([...NO_FILTERS.contracts]);
    this.minScore.set(NO_FILTERS.minScore);
    this.query.set('');
  }

  protected apply(): void {
    this.ref.close(this.draft());
  }
}

/** Lower case without accents, so "beja" finds "Béja" and "gabes" finds "Gabès". */
export function fold(text: string): string {
  return text.normalize('NFD').replace(/\p{Diacritic}/gu, '').toLowerCase();
}
