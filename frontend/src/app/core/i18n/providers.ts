import { registerLocaleData } from '@angular/common';
import localeEnGb from '@angular/common/locales/en-GB';
import localeFr from '@angular/common/locales/fr';
import { EnvironmentProviders, Injectable, inject, isDevMode, makeEnvironmentProviders, provideAppInitializer } from '@angular/core';
import {
  DefaultTranspiler,
  TRANSLOCO_TRANSPILER,
  TranspileParams,
  provideTransloco,
} from '@jsverse/transloco';

import { LanguageService, TranslationLoader, activeLang } from './language';
import { formatPlurals } from './plural';

// Number pipes in templates take the interface locale as an argument.
registerLocaleData(localeFr, 'fr');
registerLocaleData(localeEnGb, 'en-GB');

/** Transloco's {{ param }} filling, after the plurals of plural.ts. */
@Injectable()
export class PluralTranspiler extends DefaultTranspiler {
  override transpile(params: TranspileParams): unknown {
    const { value } = params;
    const text = typeof value === 'string' ? formatPlurals(value, params.params, activeLang()) : value;
    return super.transpile({ ...params, value: text });
  }
}

/** Transloco for the app; the first language is loaded before the first page opens. */
export function provideI18n(): EnvironmentProviders {
  return makeEnvironmentProviders([
    provideTransloco({
      config: {
        availableLangs: ['fr', 'en'],
        defaultLang: 'en',
        fallbackLang: 'en',
        // A key missing in French shows the English text rather than the key.
        missingHandler: { useFallbackTranslation: true, logMissingKey: isDevMode() },
        reRenderOnLangChange: true,
        prodMode: !isDevMode(),
      },
      loader: TranslationLoader,
    }),
    { provide: TRANSLOCO_TRANSPILER, useClass: PluralTranspiler },
    provideAppInitializer(() => inject(LanguageService).init()),
  ]);
}
