import { HttpErrorResponse, HttpEventType } from '@angular/common/http';
import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  OnInit,
  computed,
  inject,
  signal,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { MatButtonModule } from '@angular/material/button';
import { MatIconModule } from '@angular/material/icon';
import { RouterLink } from '@angular/router';
import { TranslocoPipe } from '@jsverse/transloco';
import { Subscription, interval, startWith, switchMap, takeWhile } from 'rxjs';

import { CandidateApi } from '../../core/api/api';
import { CandidateDetail } from '../../core/api/models';
import { CandidateSession } from '../../core/candidate-session';
import { t } from '../../core/i18n/language';
import {
  ACCEPT,
  STEPS,
  fileProblem,
  parsingErrorMessage,
  stepIndex,
  uploadErrorMessage,
} from './cv-file';

type Phase =
  | { kind: 'idle'; problem: string | null }
  | { kind: 'sending'; fileName: string; percent: number }
  | { kind: 'processing'; fileName: string | null; candidate: CandidateDetail | null }
  | { kind: 'ready'; candidate: CandidateDetail; reused: boolean }
  | { kind: 'failed'; message: string };

const POLL_MS = 2000;

@Component({
  selector: 'km-upload',
  imports: [MatButtonModule, MatIconModule, RouterLink, TranslocoPipe],
  templateUrl: './upload.html',
  styleUrl: './upload.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class Upload implements OnInit {
  private readonly api = inject(CandidateApi);
  private readonly session = inject(CandidateSession);
  private readonly destroyRef = inject(DestroyRef);

  protected readonly accept = ACCEPT;
  protected readonly steps = STEPS;
  protected readonly phase = signal<Phase>({ kind: 'idle', problem: null });
  protected readonly dragging = signal(false);
  protected readonly elapsed = signal(0);
  /** True when the account already has a profile: a new upload replaces it. */
  protected readonly replacing = signal(this.session.hasCv());

  protected readonly current = computed(() => {
    const p = this.phase();
    return p.kind === 'processing' ? stepIndex(p.candidate?.stage ?? 'queued') : -1;
  });
  protected readonly queued = computed(() => {
    const p = this.phase();
    return p.kind === 'processing' && (p.candidate === null || p.candidate.stage === 'queued');
  });

  private polling?: Subscription;
  private clock?: Subscription;

  ngOnInit(): void {
    // Back on this page while a CV is still being read (reload, other tab): resume.
    const id = this.session.id();
    if (id !== null) {
      this.api.candidate(id).subscribe({
        next: (c) => {
          if (c.status === 'processing') this.watch(id, null);
        },
        error: () => this.session.forget(),   // unknown id: the database was reset
      });
    }
  }

  protected onDragOver(event: DragEvent): void {
    event.preventDefault();
    this.dragging.set(true);
  }

  protected onDrop(event: DragEvent): void {
    event.preventDefault();
    this.dragging.set(false);
    const file = event.dataTransfer?.files?.[0];
    if (file) this.send(file);
  }

  protected onPick(input: HTMLInputElement): void {
    const file = input.files?.[0];
    input.value = '';   // choosing the same file again still triggers a change
    if (file) this.send(file);
  }

  protected reset(): void {
    this.stop();
    this.phase.set({ kind: 'idle', problem: null });
  }

  private send(file: File): void {
    const problem = fileProblem(file);
    if (problem) {
      this.phase.set({ kind: 'idle', problem });
      return;
    }
    this.phase.set({ kind: 'sending', fileName: file.name, percent: 0 });
    this.api
      .upload(file)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (event) => {
          if (event.type === HttpEventType.UploadProgress && event.total) {
            this.phase.set({ kind: 'sending', fileName: file.name,
                             percent: Math.round((100 * event.loaded) / event.total) });
          } else if (event.type === HttpEventType.Response && event.body) {
            const summary = event.body;
            this.session.remember(summary.id);
            this.replacing.set(false);
            if (summary.status === 'processing') {
              this.watch(summary.id, file.name);
            } else {
              // 200: this exact file was uploaded before; its profile is reused.
              this.api.candidate(summary.id).subscribe((c) => this.settle(c, true));
            }
          }
        },
        error: (err: HttpErrorResponse) =>
          this.phase.set({ kind: 'failed', message: uploadErrorMessage(err) }),
      });
  }

  /** Poll the candidate every 2 s until the background task ends. */
  private watch(id: number, fileName: string | null): void {
    this.stop();
    this.phase.set({ kind: 'processing', fileName, candidate: null });
    this.elapsed.set(0);
    this.clock = interval(1000)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe(() => this.elapsed.update((s) => s + 1));
    this.polling = interval(POLL_MS)
      .pipe(
        startWith(0),
        switchMap(() => this.api.candidate(id)),
        takeWhile((c) => c.status === 'processing', true),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe({
        next: (c) => {
          if (c.status === 'processing') {
            this.phase.set({ kind: 'processing', fileName, candidate: c });
          } else {
            this.settle(c, false);
          }
        },
        error: () => {
          this.stop();
          this.phase.set({ kind: 'failed',
            message: t('upload.errors.lostContact') });
        },
      });
  }

  private settle(c: CandidateDetail, reused: boolean): void {
    this.stop();
    if (c.status === 'ready') {
      this.phase.set({ kind: 'ready', candidate: c, reused });
    } else {
      this.session.forget();
      this.phase.set({ kind: 'failed', message: parsingErrorMessage(c.error) });
    }
  }

  private stop(): void {
    this.polling?.unsubscribe();
    this.clock?.unsubscribe();
  }
}
