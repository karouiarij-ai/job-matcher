import { Routes } from '@angular/router';

import { adminGuard, guestGuard, signedInGuard } from './core/auth';
import { confirmLeave } from './pages/profile/leave-guard';

/**
 * The home page and the account pages are open; the candidate pages need an
 * account, the lab an admin account. Lab pages are lazy-loaded behind
 * canMatch: other browsers never download their code.
 *
 * Titles are translation keys: KhedmaTitleStrategy writes them in the
 * interface language, and again after a switch.
 */
export const routes: Routes = [
  { path: '', title: 'titles.home', loadComponent: () => import('./pages/home/home').then((m) => m.Home) },
  {
    path: 'sign-in',
    title: 'titles.signIn',
    canMatch: [guestGuard],
    data: { mode: 'sign-in' },
    loadComponent: () => import('./pages/account/auth-page').then((m) => m.AuthPage),
  },
  {
    path: 'sign-up',
    title: 'titles.signUp',
    canMatch: [guestGuard],
    data: { mode: 'sign-up' },
    loadComponent: () => import('./pages/account/auth-page').then((m) => m.AuthPage),
  },
  {
    path: 'upload',
    title: 'titles.upload',
    canMatch: [signedInGuard],
    loadComponent: () => import('./pages/upload/upload').then((m) => m.Upload),
  },
  {
    path: 'profile',
    title: 'titles.profile',
    canMatch: [signedInGuard],
    loadComponent: () => import('./pages/profile/profile').then((m) => m.Profile),
    canDeactivate: [confirmLeave],
  },
  {
    path: 'matches',
    title: 'titles.matches',
    canMatch: [signedInGuard],
    loadComponent: () => import('./pages/matches/matches').then((m) => m.Matches),
  },
  {
    path: 'saved',
    title: 'titles.saved',
    canMatch: [signedInGuard],
    loadComponent: () => import('./pages/saved/saved').then((m) => m.Saved),
  },
  {
    path: 'admin',
    canMatch: [adminGuard],
    children: [
      {
        path: '',
        title: 'titles.lab',
        loadComponent: () => import('./lab/overview/overview').then((m) => m.LabOverview),
      },
      {
        path: 'compare',
        title: 'titles.compare',
        loadComponent: () => import('./lab/compare/compare').then((m) => m.LabCompare),
      },
      {
        path: 'reactions',
        title: 'titles.reactions',
        loadComponent: () => import('./lab/reactions/reactions').then((m) => m.LabReactions),
      },
      {
        path: 'catalogue',
        title: 'titles.catalogue',
        loadComponent: () => import('./lab/catalogue/catalogue').then((m) => m.LabCatalogue),
      },
    ],
  },
  { path: '**', redirectTo: '' },
];
