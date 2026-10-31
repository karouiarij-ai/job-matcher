import { Injectable, effect, inject } from '@angular/core';
import { Title } from '@angular/platform-browser';
import { RouterStateSnapshot, TitleStrategy } from '@angular/router';

import { activeLang, t } from './language';

/**
 * Route titles are translation keys ("titles.matches"): the tab shows
 * "Vos offres · Khedma" or "Your matches · Khedma", and changes with the language.
 */
@Injectable()
export class KhedmaTitleStrategy extends TitleStrategy {
  private readonly title = inject(Title);
  private key = 'titles.home';

  constructor() {
    super();
    effect(() => {
      activeLang();
      this.write();
    });
  }

  override updateTitle(snapshot: RouterStateSnapshot): void {
    this.key = this.buildTitle(snapshot) ?? 'titles.home';
    this.write();
  }

  private write(): void {
    const page = t(this.key);
    this.title.setTitle(this.key === 'titles.home' ? page : `${page} · Khedma`);
  }
}
