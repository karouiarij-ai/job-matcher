import { ChangeDetectionStrategy, Component, input } from '@angular/core';
import { MatIconModule } from '@angular/material/icon';

/**
 * Tone of a state: what the person should feel when reading it.
 * info: something to do next (no CV yet); wait: work in progress;
 * done: nothing left (end of the deck); error: something went wrong.
 */
export type StateTone = 'info' | 'wait' | 'done' | 'error';

/**
 * The one way a page says "nothing to show here": no CV yet, still reading,
 * empty list, end of the deck, or an error. Icon, title, a sentence, then
 * the actions. Before it, each page had its own layout for these moments.
 *
 *   <km-state icon="upload_file" heading="No matches yet">
 *     Upload your CV first…
 *     <a mat-flat-button kmStateAction routerLink="/upload">Upload my CV</a>
 *   </km-state>
 *
 * level: 1 when the state is the whole page (its title is the page title),
 * 2 when it sits inside a page (in the deck, under a page header).
 * framed: drawn inside a dashed box, used where a card would be.
 */
@Component({
  selector: 'km-state',
  imports: [MatIconModule],
  changeDetection: ChangeDetectionStrategy.OnPush,
  host: {
    class: 'km-state',
    '[class.km-state--framed]': 'framed()',
    '[attr.data-tone]': 'tone()',
    '[attr.role]': "tone() === 'error' ? 'alert' : null",
    '[attr.aria-live]': "tone() === 'wait' ? 'polite' : null",
  },
  template: `
    <span class="km-state__icon" aria-hidden="true"><mat-icon>{{ icon() }}</mat-icon></span>
    @if (level() === 1) {
      <h1 class="km-state__title">{{ heading() }}</h1>
    } @else {
      <h2 class="km-state__title">{{ heading() }}</h2>
    }
    <div class="km-state__text"><ng-content /></div>
    <div class="km-state__actions"><ng-content select="[kmStateAction]" /></div>
  `,
  styles: `
    :host {
      display: grid;
      justify-items: center;
      align-content: center;
      gap: 12px;
      max-width: 460px;
      margin: 0 auto;
      padding: 48px 8px;
      text-align: center;
      --tone: var(--mat-sys-primary);
      --tone-soft: var(--mat-sys-primary-container);
    }
    :host([data-tone='wait']) { --tone: var(--mat-sys-tertiary); --tone-soft: var(--mat-sys-tertiary-container); }
    :host([data-tone='done']) { --tone: var(--km-match); --tone-soft: var(--km-match-soft); }
    :host([data-tone='error']) { --tone: var(--km-error); --tone-soft: var(--km-error-soft); }

    :host(.km-state--framed) {
      box-sizing: border-box;
      max-width: none;
      width: 100%;
      height: 100%;
      padding: 32px 24px;
      border: 1.5px dashed var(--mat-sys-outline-variant);
      border-radius: var(--km-radius-card);
    }

    .km-state__icon {
      display: grid;
      place-items: center;
      width: 56px;
      height: 56px;
      margin-bottom: 4px;
      border-radius: 18px;
      background: var(--tone-soft);
      color: var(--tone);

      mat-icon { width: 28px; height: 28px; font-size: 28px; }
    }

    .km-state__title {
      font-size: 24px;
      font-weight: 700;
      letter-spacing: -0.015em;
      color: var(--mat-sys-on-surface);
    }

    .km-state__text {
      max-width: 40ch;
      font-size: 15.5px;
      line-height: 1.55;
      color: var(--mat-sys-on-surface-variant);
    }

    .km-state__actions {
      display: flex;
      flex-wrap: wrap;
      justify-content: center;
      gap: 8px;
      margin-top: 8px;
    }
    .km-state__actions:empty { display: none; }
  `,
})
export class StateMessage {
  readonly icon = input.required<string>();
  readonly heading = input.required<string>();
  readonly tone = input<StateTone>('info');
  readonly level = input<1 | 2>(2);
  readonly framed = input(false);
}
