import { ChangeDetectionStrategy, Component, input } from '@angular/core';

/** Stand-in for a page that a later step builds; the route title comes from the router. */
@Component({
  selector: 'km-upcoming',
  template: `
    <h1>{{ heading() }}</h1>
    <p>This page is built in a later step.</p>
  `,
  styles: `
    :host { display: grid; gap: 12px; padding-top: 24px; }
    h1 { font-size: 32px; font-weight: 700; }
    p { color: var(--mat-sys-on-surface-variant); }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class Upcoming {
  /** Bound from the route's data by withComponentInputBinding(). */
  readonly heading = input('Coming soon');
}
