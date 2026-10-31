import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  ElementRef,
  afterNextRender,
  computed,
  effect,
  inject,
  untracked,
} from '@angular/core';
import { takeUntilDestroyed, toSignal } from '@angular/core/rxjs-interop';
import { MatButtonModule } from '@angular/material/button';
import { MatIconModule, MatIconRegistry } from '@angular/material/icon';
import { MatMenuModule } from '@angular/material/menu';
import { MatTooltipModule } from '@angular/material/tooltip';
import { NavigationEnd, Router, RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { TranslocoPipe } from '@jsverse/transloco';
import { filter, map } from 'rxjs';

import { ApiStatusService } from './core/api-status';
import { AuthService, landing, safeNext } from './core/auth';
import { CandidateSession } from './core/candidate-session';
import { LANGS, LANG_NAMES, LanguageService, t } from './core/i18n/language';
import { PwaService } from './core/pwa';
import { ThemeService } from './core/theme';
import { StateMessage } from './core/ui/state';

const THEME_LABEL = { system: 'shell.theme.system', light: 'shell.theme.light', dark: 'shell.theme.dark' } as const;
const THEME_ICON = { system: 'contrast', light: 'light_mode', dark: 'dark_mode' } as const;

/** The candidate pages: a row of links on wide screens, a tab bar at the bottom on phones. */
const TABS = [
  { path: '/matches', label: 'shell.tabs.matches', icon: 'style' },
  { path: '/saved', label: 'shell.tabs.saved', icon: 'bookmark' },
  { path: '/profile', label: 'shell.tabs.profile', icon: 'person' },
] as const;

@Component({
  selector: 'app-root',
  imports: [
    RouterOutlet,
    RouterLink,
    RouterLinkActive,
    MatButtonModule,
    MatIconModule,
    MatMenuModule,
    MatTooltipModule,
    StateMessage,
    TranslocoPipe,
  ],
  templateUrl: './app.html',
  styleUrl: './app.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
  host: { '[class.has-tabs]': 'showTabs()' },
})
export class App {
  protected readonly theme = inject(ThemeService);
  protected readonly candidate = inject(CandidateSession);
  protected readonly auth = inject(AuthService);
  protected readonly api = inject(ApiStatusService).status;
  protected readonly pwa = inject(PwaService);
  private readonly router = inject(Router);

  protected readonly tabs = TABS;
  protected readonly lang = inject(LanguageService).lang;
  protected readonly langs = LANGS;
  protected readonly langNames = LANG_NAMES;
  protected readonly langName = computed(() => LANG_NAMES[this.lang()]);

  /** The path of the current page, without query string or fragment. */
  private readonly path = toSignal(
    this.router.events.pipe(
      filter((e) => e instanceof NavigationEnd),
      map(() => this.router.url.split(/[?#]/)[0]),
    ),
    { initialValue: '/' },
  );

  /** The admin lab has its own navigation; the candidate side never links to it. */
  protected readonly inLab = computed(() => this.path().startsWith('/admin'));

  /** On the sign-in and sign-up pages a "Sign in" button in the header leads nowhere new. */
  protected readonly onAuthPage = computed(() => ['/sign-in', '/sign-up'].includes(this.path()));

  /** The tab bar is shown (on phones, see app.scss) once the candidate has a CV. */
  protected readonly showTabs = computed(() => !this.inLab() && this.auth.signedIn() && this.candidate.hasCv());

  /** The first letter of the address, shown on the account button. */
  protected readonly initial = computed(() => (this.auth.user()?.email ?? '?').charAt(0).toUpperCase());

  protected readonly themeLabel = computed(() => t(THEME_LABEL[this.theme.mode()]));
  protected readonly themeIcon = computed(() => THEME_ICON[this.theme.mode()]);
  protected readonly apiTooltip = computed(() => {
    const s = this.api();
    if (s.state === 'online') {
      const h = s.health;
      return t('shell.api.tooltip', { postgres: h.postgres.split(' ')[0],
        pgvector: h.pgvector ?? t('shell.api.missing'), count: h.models.length });
    }
    return s.state === 'offline' ? t('shell.api.offlineTooltip') : t('shell.api.checkingTooltip');
  });

  constructor() {
    // Material Symbols (loaded in index.html) instead of the older Material Icons font.
    inject(MatIconRegistry).setDefaultFontSetClass('material-symbols-outlined');

    // The header's height as --km-bar-h, for pages that fill the screen: it
    // changes with the breakpoint and with the lab's second row of links.
    const host = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;
    const destroyRef = inject(DestroyRef);
    afterNextRender(() => {
      const bar = host.querySelector<HTMLElement>('.bar');
      if (!bar || typeof ResizeObserver === 'undefined') return;
      const observer = new ResizeObserver(() => host.style.setProperty('--km-bar-h', `${bar.offsetHeight}px`));
      observer.observe(bar);
      destroyRef.onDestroy(() => observer.disconnect());
    });

    // Opened offline, the app could not ask who is signed in, and the guards
    // sent the person to sign-in. Back online: ask again, and if the session
    // is still valid, go where they were going.
    effect(() => {
      if (!this.pwa.online() || !this.auth.unknown()) return;
      untracked(() => {
        void this.auth.restore().then(() => {
          if (!this.auth.signedIn() || !this.onAuthPage()) return;
          const next = safeNext(this.router.parseUrl(this.router.url).queryParams['next']);
          void this.router.navigateByUrl(landing(next, this.candidate.hasCv()));
        });
      });
    });

    // On a phone the lab links scroll sideways: keep the current page's link in view.
    this.router.events
      .pipe(filter((e) => e instanceof NavigationEnd), takeUntilDestroyed())
      .subscribe(() => setTimeout(() => host.querySelector('.nav .is-active')
        ?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' })));
  }

  protected install(): void {
    void this.pwa.install();
  }

  protected signOut(): void {
    this.auth.signOut().subscribe(() => void this.router.navigateByUrl('/'));
  }
}
