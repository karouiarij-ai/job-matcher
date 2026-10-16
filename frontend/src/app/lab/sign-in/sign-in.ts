import { HttpErrorResponse } from '@angular/common/http';
import { ChangeDetectionStrategy, Component, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButtonModule } from '@angular/material/button';
import { MatFormFieldModule } from '@angular/material/form-field';
import { MatInputModule } from '@angular/material/input';
import { Router } from '@angular/router';

import { AdminSession } from '../../core/admin-session';
import { AdminApi } from '../../core/api/admin-api';

@Component({
  selector: 'km-lab-sign-in',
  imports: [FormsModule, MatButtonModule, MatFormFieldModule, MatInputModule],
  template: `
    <form class="card" (ngSubmit)="submit()">
      <h1>Open the lab</h1>
      <p>The lab compares models and fusion methods on every CV, test set included.
        Enter the value of <code>ADMIN_TOKEN</code> from the backend's <code>.env</code>.</p>
      <mat-form-field appearance="outline">
        <mat-label>Admin token</mat-label>
        <input matInput id="admin-token" name="token" type="password" autocomplete="off"
               required [(ngModel)]="token" />
      </mat-form-field>
      @if (error()) {
        <p class="error" role="alert">{{ error() }}</p>
      }
      <button mat-flat-button type="submit" [disabled]="checking() || !token">
        {{ checking() ? 'Checking…' : 'Open the lab' }}
      </button>
    </form>
  `,
  styles: `
    :host { display: grid; place-items: start center; padding-top: 48px; }
    .card { width: min(440px, 100%); display: grid; gap: 16px; padding: 28px;
      border-radius: var(--km-radius-card); background: var(--mat-sys-surface-container-low);
      border: 1px solid var(--mat-sys-outline-variant); box-sizing: border-box; }
    h1 { font-size: 28px; font-weight: 700; }
    p { color: var(--mat-sys-on-surface-variant); line-height: 1.5; }
    code { font-size: 14px; }
    .error { color: var(--mat-sys-error); font-weight: 600; }
  `,
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class LabSignIn {
  private readonly api = inject(AdminApi);
  private readonly session = inject(AdminSession);
  private readonly router = inject(Router);

  protected token = '';
  protected readonly checking = signal(false);
  protected readonly error = signal<string | null>(null);

  protected submit(): void {
    const token = this.token.trim();
    if (!token) return;
    this.checking.set(true);
    this.error.set(null);
    this.api.checkToken(token).subscribe({
      next: () => {
        this.session.open(token);
        this.router.navigateByUrl('/admin');
      },
      error: (err: HttpErrorResponse) => {
        this.checking.set(false);
        this.error.set(
          err.status === 401 ? 'This token does not match ADMIN_TOKEN in the backend .env.'
          : err.status === 503 ? 'The admin routes are off: set ADMIN_TOKEN in .env and restart the API.'
          : 'The API does not answer. Start it with uvicorn app.main:app.',
        );
      },
    });
  }
}
