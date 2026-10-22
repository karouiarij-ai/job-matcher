import { Routes } from '@angular/router';

import { adminGuard } from './core/admin-session';
import { confirmLeave } from './pages/profile/leave-guard';

/**
 * Candidate pages at the root, the admin lab under /admin. Lab pages are
 * lazy-loaded: a candidate's browser never downloads their code.
 */
export const routes: Routes = [
  { path: '', title: 'Khedma', loadComponent: () => import('./pages/home/home').then((m) => m.Home) },
  {
    path: 'upload',
    title: 'Upload your CV · Khedma',
    loadComponent: () => import('./pages/upload/upload').then((m) => m.Upload),
  },
  {
    path: 'profile',
    title: 'Your profile · Khedma',
    loadComponent: () => import('./pages/profile/profile').then((m) => m.Profile),
    canDeactivate: [confirmLeave],
  },
  {
    path: 'matches',
    title: 'Your matches · Khedma',
    loadComponent: () => import('./pages/matches/matches').then((m) => m.Matches),
  },
  {
    path: 'saved',
    title: 'Saved offers · Khedma',
    loadComponent: () => import('./pages/saved/saved').then((m) => m.Saved),
  },
  {
    path: 'admin',
    children: [
      {
        path: 'sign-in',
        title: 'Lab sign-in · Khedma',
        loadComponent: () => import('./lab/sign-in/sign-in').then((m) => m.LabSignIn),
      },
      {
        path: '',
        title: 'Lab · Khedma',
        canMatch: [adminGuard],
        loadComponent: () => import('./lab/overview/overview').then((m) => m.LabOverview),
      },
      {
        path: 'compare',
        title: 'Compare rankings · Khedma',
        canMatch: [adminGuard],
        loadComponent: () => import('./lab/compare/compare').then((m) => m.LabCompare),
      },
      {
        path: 'reactions',
        title: 'Reactions · Khedma',
        canMatch: [adminGuard],
        loadComponent: () => import('./lab/reactions/reactions').then((m) => m.LabReactions),
      },
      {
        path: 'catalogue',
        title: 'Catalogue refresh · Khedma',
        canMatch: [adminGuard],
        loadComponent: () => import('./lab/catalogue/catalogue').then((m) => m.LabCatalogue),
      },
    ],
  },
  { path: '**', redirectTo: '' },
];
