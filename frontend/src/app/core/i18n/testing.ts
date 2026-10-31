import { EnvironmentProviders, importProvidersFrom, makeEnvironmentProviders } from '@angular/core';
import { TRANSLOCO_TRANSPILER, TranslocoTestingModule } from '@jsverse/transloco';

import en from '../../../i18n/en.json';
import fr from '../../../i18n/fr.json';
import { PluralTranspiler } from './providers';

/** Both languages loaded synchronously, English active: what every spec starts with (test-setup.ts). */
export function provideTestI18n(): EnvironmentProviders {
  return makeEnvironmentProviders([
    importProvidersFrom(TranslocoTestingModule.forRoot({
      langs: { en, fr },
      preloadLangs: true,
      translocoConfig: { availableLangs: ['fr', 'en'], defaultLang: 'en', fallbackLang: 'en',
        missingHandler: { useFallbackTranslation: true } },
    })),
    { provide: TRANSLOCO_TRANSPILER, useClass: PluralTranspiler },
  ]);
}
