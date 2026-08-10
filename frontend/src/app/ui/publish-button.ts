import { Component, inject, input, signal } from '@angular/core';

import { Api } from '../core/api';
import { PublishRequest, PublishResult } from '../core/models';
import { describe } from '../core/state';

/**
 * Publishes the current report to Confluence.
 *
 * Sends only the report *kind* and its parameters — the server regenerates
 * the storage-format markup itself, so the browser can never inject
 * arbitrary markup into a Confluence page.
 */
@Component({
  selector: 'app-publish-button',
  template: `
    <div class="publish">
      <label class="style" title="Table Filter needs the Stiltsoft app on your Confluence instance">
        <select [value]="style()" (change)="style.set($any($event.target).value)">
          <option value="plain">Static table</option>
          <option value="table-filter">Table Filter macro</option>
        </select>
      </label>
      <button type="button" [disabled]="busy()" (click)="publish()">
        {{ busy() ? 'Publishing…' : 'Publish to Confluence' }}
      </button>
      @if (result(); as page) {
        <a class="result" [href]="page.url" target="_blank" rel="noopener noreferrer">
          {{ page.action }} · {{ page.title }}
        </a>
      }
      @if (error(); as message) {
        <span class="error">{{ message }}</span>
      }
    </div>
  `,
  styles: `
    .publish {
      display: flex;
      align-items: center;
      gap: 0.5rem;
      flex-wrap: wrap;
    }
    select {
      padding: 0.4rem 0.5rem;
      border: 1px solid var(--border);
      border-radius: 8px;
      background: var(--surface);
      color: var(--text);
      font: inherit;
      font-size: 0.8rem;
    }
    button {
      padding: 0.45rem 0.9rem;
      border: 1px solid var(--accent);
      border-radius: 8px;
      background: var(--accent);
      color: var(--accent-contrast);
      font: inherit;
      font-size: 0.82rem;
      font-weight: 550;
      cursor: pointer;
    }
    button:disabled { opacity: 0.6; cursor: progress; }
    button:hover:not(:disabled) { filter: brightness(1.08); }
    .result {
      font-size: 0.8rem;
      color: var(--ok);
      text-decoration: none;
    }
    .result:hover { text-decoration: underline; }
    .error { font-size: 0.8rem; color: var(--bad); }
  `,
})
export class PublishButton {
  private readonly api = inject(Api);

  /** Built fresh on click so it always reflects the current filters. */
  readonly request = input.required<() => PublishRequest>();

  readonly style = signal<'plain' | 'table-filter'>('plain');
  readonly busy = signal(false);
  readonly result = signal<PublishResult | null>(null);
  readonly error = signal<string | null>(null);

  publish(): void {
    this.busy.set(true);
    this.result.set(null);
    this.error.set(null);
    this.api.publish({ ...this.request()(), table_style: this.style() }).subscribe({
      next: (page) => {
        this.result.set(page);
        this.busy.set(false);
      },
      error: (err) => {
        this.error.set(describe(err));
        this.busy.set(false);
      },
    });
  }
}
