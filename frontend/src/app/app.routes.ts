import { Routes } from '@angular/router';

import { adminGuard, guestGuard, signedInGuard } from './core/auth';
import { confirmLeave } from './pages/profile/leave-guard';

/**
 * The home page and the account pages are open; the candidate pages need an
 * account, the lab an admin account. Lab pages are lazy-loaded behind
 * canMatch: other browsers never download their code.
 */
export const routes: Routes = [
  { path: '', title: 'Khedma', loadComponent: () => import('./pages/home/home').then((m) => m.Home) },
  {
    path: 'sign-in',
    title: 'Sign in · Khedma',
    canMatch: [guestGuard],
    data: { mode: 'sign-in' },
    loadComponent: () => import('./pages/account/auth-page').then((m) => m.AuthPage),
  },
  {
    path: 'sign-up',
    title: 'Create your account · Khedma',
    canMatch: [guestGuard],
    data: { mode: 'sign-up' },
    loadComponent: () => import('./pages/account/auth-page').then((m) => m.AuthPage),
  },
  {
    path: 'upload',
    title: 'Upload your CV · Khedma',
    canMatch: [signedInGuard],
    loadComponent: () => import('./pages/upload/upload').then((m) => m.Upload),
  },
  {
    path: 'profile',
    title: 'Your profile · Khedma',
    canMatch: [signedInGuard],
    loadComponent: () => import('./pages/profile/profile').then((m) => m.Profile),
    canDeactivate: [confirmLeave],
  },
  {
    path: 'matches',
    title: 'Your matches · Khedma',
    canMatch: [signedInGuard],
    loadComponent: () => import('./pages/matches/matches').then((m) => m.Matches),
  },
  {
    path: 'saved',
    title: 'Saved offers · Khedma',
    canMatch: [signedInGuard],
    loadComponent: () => import('./pages/saved/saved').then((m) => m.Saved),
  },
  {
    path: 'admin',
    canMatch: [adminGuard],
    children: [
      {
        path: '',
        title: 'Lab · Khedma',
        loadComponent: () => import('./lab/overview/overview').then((m) => m.LabOverview),
      },
      {
        path: 'compare',
        title: 'Compare rankings · Khedma',
        loadComponent: () => import('./lab/compare/compare').then((m) => m.LabCompare),
      },
      {
        path: 'reactions',
        title: 'Reactions · Khedma',
        loadComponent: () => import('./lab/reactions/reactions').then((m) => m.LabReactions),
      },
      {
        path: 'catalogue',
        title: 'Catalogue refresh · Khedma',
        loadComponent: () => import('./lab/catalogue/catalogue').then((m) => m.LabCatalogue),
      },
    ],
  },
  { path: '**', redirectTo: '' },
];
