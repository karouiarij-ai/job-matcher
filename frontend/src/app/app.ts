import { ChangeDetectionStrategy, Component, computed, inject } from '@angular/core';
import { toSignal } from '@angular/core/rxjs-interop';
import { MatButtonModule } from '@angular/material/button';
import { MatIconModule, MatIconRegistry } from '@angular/material/icon';
import { MatMenuModule } from '@angular/material/menu';
import { MatTooltipModule } from '@angular/material/tooltip';
import { NavigationEnd, Router, RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { filter, map } from 'rxjs';

import { ApiStatusService } from './core/api-status';
import { AuthService } from './core/auth';
import { CandidateSession } from './core/candidate-session';
import { ThemeService } from './core/theme';

const THEME_LABEL = { system: 'Theme: system', light: 'Theme: light', dark: 'Theme: dark' } as const;
const THEME_ICON = { system: 'contrast', light: 'light_mode', dark: 'dark_mode' } as const;

@Component({
  selector: 'app-root',
  imports: [RouterOutlet, RouterLink, RouterLinkActive, MatButtonModule, MatIconModule, MatMenuModule, MatTooltipModule],
  templateUrl: './app.html',
  styleUrl: './app.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class App {
  protected readonly theme = inject(ThemeService);
  protected readonly candidate = inject(CandidateSession);
  protected readonly auth = inject(AuthService);
  protected readonly api = inject(ApiStatusService).status;
  private readonly router = inject(Router);

  /** The admin lab has its own navigation; the candidate side never links to it. */
  protected readonly inLab = toSignal(
    this.router.events.pipe(
      filter((e) => e instanceof NavigationEnd),
      map(() => this.router.url.startsWith('/admin')),
    ),
    { initialValue: false },
  );

  /** The first letter of the address, shown on the account button. */
  protected readonly initial = computed(() => (this.auth.user()?.email ?? '?').charAt(0).toUpperCase());

  protected readonly themeLabel = computed(() => THEME_LABEL[this.theme.mode()]);
  protected readonly themeIcon = computed(() => THEME_ICON[this.theme.mode()]);
  protected readonly apiTooltip = computed(() => {
    const s = this.api();
    if (s.state === 'online') {
      const h = s.health;
      return `PostgreSQL ${h.postgres.split(' ')[0]}, pgvector ${h.pgvector ?? 'missing'}, ` +
        `${h.models.length} embedding models loaded`;
    }
    return s.state === 'offline'
      ? 'FastAPI does not answer: start it with uvicorn app.main:app'
      : 'Checking the API';
  });

  constructor() {
    // Material Symbols (loaded in index.html) instead of the older Material Icons font.
    inject(MatIconRegistry).setDefaultFontSetClass('material-symbols-outlined');
  }

  protected signOut(): void {
    this.auth.signOut().subscribe(() => void this.router.navigateByUrl('/'));
  }
}
