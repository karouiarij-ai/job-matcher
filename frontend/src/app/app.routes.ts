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
    loadComponent: () => import('./pages/upcoming/upcoming').then((m) => m.Upcoming),
    data: { heading: 'Your matches' },
  },
  {
    path: 'saved',
    title: 'Saved offers · Khedma',
    loadComponent: () => import('./pages/upcoming/upcoming').then((m) => m.Upcoming),
    data: { heading: 'Saved offers' },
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
    ],
  },
  { path: '**', redirectTo: '' },
];
