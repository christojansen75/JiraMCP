import { Component, input } from '@angular/core';

@Component({
  selector: 'app-loading',
  template: `
    <div class="loading" role="status">
      <span class="spinner"></span>
      <span>{{ message() }}</span>
    </div>
  `,
  styles: `
    .loading {
      display: flex;
      align-items: center;
      gap: 0.6rem;
      padding: 2.5rem 1rem;
      color: var(--text-muted);
      font-size: 0.88rem;
      justify-content: center;
    }
    .spinner {
      width: 15px;
      height: 15px;
      border: 2px solid var(--border);
      border-top-color: var(--accent);
      border-radius: 50%;
      animation: spin 700ms linear infinite;
    }
    @keyframes spin { to { transform: rotate(360deg); } }
    @media (prefers-reduced-motion: reduce) {
      .spinner { animation-duration: 2.5s; }
    }
  `,
})
export class Loading {
  readonly message = input('Asking Jira…');
}

@Component({
  selector: 'app-error',
  template: `
    <div class="error" role="alert">
      <strong>{{ title() }}</strong>
      <p>{{ message() }}</p>
      @if (hint()) {
        <p class="hint">{{ hint() }}</p>
      }
    </div>
  `,
  styles: `
    .error {
      border: 1px solid var(--bad);
      background: var(--bad-soft);
      border-radius: 12px;
      padding: 0.9rem 1rem;
      color: var(--text);
    }
    strong { display: block; margin-bottom: 0.25rem; }
    p { margin: 0; font-size: 0.85rem; color: var(--text-muted); }
    .hint { margin-top: 0.4rem; font-size: 0.8rem; opacity: 0.85; }
  `,
})
export class ErrorPanel {
  readonly title = input('Something went wrong');
  readonly message = input.required<string>();
  readonly hint = input('');
}

@Component({
  selector: 'app-warnings',
  template: `
    @if (warnings().length) {
      <details class="warnings">
        <summary>{{ warnings().length }} data caveat(s)</summary>
        <ul>
          @for (warning of warnings(); track warning) {
            <li>{{ warning }}</li>
          }
        </ul>
      </details>
    }
  `,
  styles: `
    .warnings {
      border: 1px solid var(--warn);
      background: var(--warn-soft);
      border-radius: 10px;
      padding: 0.5rem 0.8rem;
      font-size: 0.82rem;
    }
    summary { cursor: pointer; color: var(--warn); font-weight: 550; }
    ul { margin: 0.5rem 0 0; padding-left: 1.1rem; color: var(--text-muted); }
    li { margin-bottom: 0.25rem; }
  `,
})
export class Warnings {
  readonly warnings = input.required<string[]>();
}
