import { COMMA, ENTER, SEMICOLON } from '@angular/cdk/keycodes';
import { ChangeDetectionStrategy, Component, input, model, signal } from '@angular/core';
import { MatChipEditedEvent, MatChipInputEvent, MatChipsModule } from '@angular/material/chips';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatIconModule } from '@angular/material/icon';
import { TranslocoPipe } from '@jsverse/transloco';

import { t } from '../../core/i18n/language';
import { LIMITS, addItems, squash } from './profile-form';

/**
 * An editable list of short texts shown as chips: skills, degrees, languages.
 *
 * Type and press Enter or a comma to add; paste a comma-separated list to add
 * several at once; click a chip to fix a typo; the cross removes it. Duplicates
 * (ignoring case) and items over the API's limits are refused with a visible
 * reason instead of disappearing silently.
 */
@Component({
  selector: 'km-chip-list',
  // Long items (a degree with its school) wrap inside their chip: see styles.scss.
  host: { class: 'km-chip-list' },
  imports: [MatChipsModule, MatFormFieldModule, MatIconModule, TranslocoPipe],
  template: `
    <mat-form-field appearance="outline" class="field" subscriptSizing="dynamic">
      <mat-label>{{ label() }}</mat-label>
      <mat-chip-grid #grid [attr.aria-label]="label()">
        @for (item of items(); track item) {
          <mat-chip-row [editable]="true" (edited)="edit(item, $event)" (removed)="remove(item)"
                        [class.is-new]="added().has(item)" [aria-description]="'chips.editHint' | transloco">
            {{ item }}
            <button matChipRemove type="button" [attr.aria-label]="'chips.remove' | transloco: { item }">
              <mat-icon>cancel</mat-icon>
            </button>
          </mat-chip-row>
        }
        <input [placeholder]="items().length >= max() ? ('chips.limit' | transloco) : (placeholder() ?? ('chips.placeholder' | transloco))"
               [disabled]="items().length >= max()"
               [matChipInputFor]="grid" [matChipInputSeparatorKeyCodes]="separators"
               [matChipInputAddOnBlur]="true" (matChipInputTokenEnd)="add($event)"
               (paste)="paste($event)" />
      </mat-chip-grid>
      <mat-hint>{{ notice() ?? hint() }}</mat-hint>
      <mat-hint align="end" class="count">{{ items().length }}&nbsp;/&nbsp;{{ max() }}</mat-hint>
    </mat-form-field>
  `,
  styles: `
    .field { width: 100%; }
    /* The counter never wraps: "18 / 60" stays on one line beside the hint. */
    .count { flex: none; white-space: nowrap; padding-left: 12px; font-variant-numeric: tabular-nums; }
    mat-chip-row.is-new {
      --mat-chip-elevated-container-color: var(--km-match-soft);
      --mat-chip-label-text-color: var(--km-match);
      animation: pop 320ms ease-out;
    }
    @keyframes pop { from { transform: scale(0.6); opacity: 0; } }
    @media (prefers-reduced-motion: reduce) { mat-chip-row.is-new { animation: none; } }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class ChipList {
  readonly items = model.required<string[]>();
  readonly label = input.required<string>();
  /** By default "Type and press Enter" in the interface language. */
  readonly placeholder = input<string | null>(null);
  readonly hint = input('');
  readonly max = input<number>(LIMITS.skills);

  protected readonly separators = [ENTER, COMMA, SEMICOLON] as const;
  /** Why the last entry was (partly) refused; cleared on the next success. */
  protected readonly notice = signal<string | null>(null);
  /** Chips added in this visit, highlighted so the candidate sees their changes. */
  protected readonly added = signal(new Set<string>());

  protected add(event: MatChipInputEvent): void {
    this.take(event.value);
    event.chipInput.clear();
  }

  /** A pasted list ("Python, SQL; Docker") becomes several chips at once. */
  protected paste(event: ClipboardEvent): void {
    const text = event.clipboardData?.getData('text') ?? '';
    if (!/[,;\n]/.test(text)) return;   // a single item: let the input take it normally
    event.preventDefault();
    this.take(text);
  }

  protected remove(item: string): void {
    this.items.update((list) => list.filter((s) => s !== item));
    this.notice.set(null);
  }

  protected edit(item: string, event: MatChipEditedEvent): void {
    const value = squash(event.value);
    if (!value) return this.remove(item);
    if (value === item) return;
    const rest = this.items().filter((s) => s !== item);
    const result = addItems(rest, value, this.max());
    if (result.list.length === rest.length) {
      this.notice.set(this.refusal(result) ?? null);
      return;   // refused: the old chip stays as it was
    }
    // Keep the edited chip where it was.
    const at = this.items().indexOf(item);
    const list = [...rest];
    list.splice(at, 0, value);
    this.items.set(list);
    this.mark([value]);
    this.notice.set(null);
  }

  private take(raw: string): void {
    const before = this.items();
    const result = addItems(before, raw, this.max());
    if (result.list.length !== before.length) {
      this.items.set(result.list);
      this.mark(result.list.slice(before.length));
    }
    this.notice.set(this.refusal(result));
  }

  private mark(items: string[]): void {
    this.added.update((set) => new Set([...set, ...items]));
  }

  private refusal(r: ReturnType<typeof addItems>): string | null {
    const parts: string[] = [];
    if (r.duplicates.length) parts.push(t('chips.duplicates', { items: r.duplicates.join(', ') }));
    if (r.tooLong.length) parts.push(t('chips.tooLong', { max: LIMITS.item, items: r.tooLong.join(', ') }));
    if (r.overflow.length) parts.push(t('chips.overflow', { max: this.max(), items: r.overflow.join(', ') }));
    if (!parts.length) return null;
    const text = parts.join('; ');
    return text[0].toUpperCase() + text.slice(1) + '.';
  }
}
