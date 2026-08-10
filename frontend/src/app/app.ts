import { Component, computed, effect, inject, signal } from '@angular/core';
import { RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';

import { DashboardState } from './core/state';

type Theme = 'light' | 'dark' | 'system';
const THEME_KEY = 'jcmcp.theme';

@Component({
  selector: 'app-root',
  imports: [RouterLink, RouterLinkActive, RouterOutlet],
  templateUrl: './app.html',
  styleUrl: './app.css',
})
export class App {
  readonly state = inject(DashboardState);

  readonly theme = signal<Theme>(readTheme());
  readonly themeLabel = computed(
    () => ({ light: 'Light', dark: 'Dark', system: 'System' })[this.theme()],
  );

  constructor() {
    this.state.bootstrap();
    effect(() => {
      const theme = this.theme();
      document.documentElement.dataset['theme'] = theme;
      localStorage.setItem(THEME_KEY, theme);
    });
  }

  cycleTheme(): void {
    const order: Theme[] = ['system', 'light', 'dark'];
    const next = order[(order.indexOf(this.theme()) + 1) % order.length];
    this.theme.set(next);
  }

  onBoardChange(value: string): void {
    if (value) this.state.selectBoard(Number(value));
  }

  onSprintChange(value: string): void {
    this.state.sprintId.set(value ? Number(value) : null);
  }
}

function readTheme(): Theme {
  const stored = localStorage.getItem(THEME_KEY);
  return stored === 'light' || stored === 'dark' ? stored : 'system';
}
