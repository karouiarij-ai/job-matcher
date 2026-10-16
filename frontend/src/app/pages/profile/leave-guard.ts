import { CanDeactivateFn } from '@angular/router';

import type { Profile } from './profile';

/**
 * Ask before leaving the profile page with unsaved corrections. A plain
 * confirm() is enough here: it is rare, blocking on purpose, and accessible.
 */
export const confirmLeave: CanDeactivateFn<Profile> = (page) =>
  page.canLeave() || confirm('You have unsaved corrections to your profile. Leave without saving?');
