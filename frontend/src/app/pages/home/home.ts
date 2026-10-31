import { ChangeDetectionStrategy, Component, computed, inject } from '@angular/core';
import { MatButtonModule } from '@angular/material/button';
import { MatIconModule } from '@angular/material/icon';
import { RouterLink } from '@angular/router';
import { TranslocoPipe } from '@jsverse/transloco';

import { AuthService } from '../../core/auth';
import { CandidateSession } from '../../core/candidate-session';
import { PwaService } from '../../core/pwa';
import { MatchCard } from '../matches/match-card';
import { sampleMatch } from './sample-match';

@Component({
  selector: 'km-home',
  imports: [MatButtonModule, MatIconModule, MatchCard, RouterLink, TranslocoPipe],
  templateUrl: './home.html',
  styleUrl: './home.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class Home {
  protected readonly auth = inject(AuthService);
  protected readonly candidate = inject(CandidateSession);
  protected readonly pwa = inject(PwaService);

  /** Guest, signed in without a CV yet, or returning with a CV: the hero speaks to each. */
  protected readonly visitor = computed(() =>
    !this.auth.signedIn() ? 'guest' : this.candidate.hasCv() ? 'returning' : 'new');

  /** Desktop only: an example card beside the hero, drawn by the real match card. */
  protected readonly sample = sampleMatch(new Date());
}
