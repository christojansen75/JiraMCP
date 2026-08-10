import { Routes } from '@angular/router';

export const routes: Routes = [
  { path: '', pathMatch: 'full', redirectTo: 'overview' },
  {
    path: 'overview',
    title: 'Sprint overview',
    loadComponent: () => import('./pages/overview').then((m) => m.OverviewPage),
  },
  {
    path: 'developers',
    title: 'Developer history',
    loadComponent: () => import('./pages/developers').then((m) => m.DevelopersPage),
  },
  {
    path: 'refinement',
    title: 'Refinement readiness',
    loadComponent: () => import('./pages/refinement').then((m) => m.RefinementPage),
  },
  {
    path: 'quiet',
    title: 'Quiet work',
    loadComponent: () => import('./pages/quiet').then((m) => m.QuietPage),
  },
  {
    path: 'settings',
    title: 'Connection',
    loadComponent: () => import('./pages/settings').then((m) => m.SettingsPage),
  },
  { path: '**', redirectTo: 'overview' },
];
