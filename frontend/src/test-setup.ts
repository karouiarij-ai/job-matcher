import { TestBed } from '@angular/core/testing';

import { resetLanguageForTests } from './app/core/i18n/language';
import { provideTestI18n } from './app/core/i18n/testing';

// Every spec gets Transloco with both languages, English active, so
// templates using the transloco pipe render as before the translation.
beforeEach(() => {
  resetLanguageForTests();
  TestBed.configureTestingModule({ providers: [provideTestI18n()] });
});
