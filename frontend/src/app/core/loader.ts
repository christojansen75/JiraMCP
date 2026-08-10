import { signal } from '@angular/core';
import { Observable, Subscription } from 'rxjs';

import { describe } from './state';

/**
 * Minimal request-state holder: data / loading / error as signals, with
 * in-flight cancellation so rapid sprint switching can't render a stale
 * response over a newer one.
 */
export class Loader<T> {
  readonly data = signal<T | null>(null);
  readonly error = signal<string | null>(null);
  readonly loading = signal(false);

  private subscription: Subscription | null = null;

  load(source: Observable<T>): void {
    this.subscription?.unsubscribe();
    this.loading.set(true);
    this.error.set(null);
    this.subscription = source.subscribe({
      next: (value) => {
        this.data.set(value);
        this.loading.set(false);
      },
      error: (err) => {
        this.error.set(describe(err));
        this.loading.set(false);
      },
    });
  }

  reset(): void {
    this.subscription?.unsubscribe();
    this.subscription = null;
    this.data.set(null);
    this.error.set(null);
    this.loading.set(false);
  }
}

export function createLoader<T>(): Loader<T> {
  return new Loader<T>();
}
