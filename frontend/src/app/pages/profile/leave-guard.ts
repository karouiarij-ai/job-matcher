import { CanDeactivateFn } from '@angular/router';

import { t } from '../../core/i18n/language';
import type { Profile } from './profile';

/**
 * Ask before leaving the profile page with unsaved corrections. A plain
 * confirm() is enough here: it is rare, blocking on purpose, and accessible.
 */
export const confirmLeave: CanDeactivateFn<Profile> = (page) =>
  page.canLeave() || confirm(t('profile.leave'));
