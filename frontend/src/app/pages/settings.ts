import { Component, inject, signal } from '@angular/core';

import { Api } from '../core/api';
import { DashboardState } from '../core/state';
import { ErrorPanel } from '../ui/states';

@Component({
  selector: 'app-settings',
  imports: [ErrorPanel],
  template: `
    <header class="page-head">
      <div>
        <h1>Connection</h1>
        <p class="sub">
          Everything here comes from the backend's <code>.env</code> — change it
          there, not in the browser.
        </p>
      </div>
      <div class="actions">
        <button type="button" class="ghost" (click)="clearCache()">
          {{ cacheCleared() ? 'Cache cleared' : 'Clear cache' }}
        </button>
      </div>
    </header>

    @if (state.healthError(); as message) {
      <app-error
        title="Not connected"
        [message]="message"
        hint="Start the API with: python -m jira_confluence_mcp.api"
      />
    }

    @if (state.health(); as health) {
      <section class="panel">
        <h2>Jira</h2>
        <dl>
          <dt>Status</dt>
          <dd [class.ok]="health.ok" [class.bad]="!health.ok">
            {{ health.ok ? 'Connected as ' + health.user : 'Not connected' }}
          </dd>
          <dt>Base URL</dt>
          <dd>{{ health.jira_base_url }}</dd>
          <dt>Deployment</dt>
          <dd>{{ health.deployment === 'cloud' ? 'Cloud' : 'Data Center / Server' }}</dd>
          <dt>Story points field</dt>
          <dd>
            {{ health.story_points_field ?? 'not found' }}
            @if (!health.story_points_field) {
              <span class="hint">— set JIRA_STORY_POINTS_FIELD</span>
            }
          </dd>
          <dt>Default project</dt>
          <dd>{{ health.defaults.project_key ?? '—' }}</dd>
          <dt>Default board</dt>
          <dd>{{ health.defaults.board_id ?? '—' }}</dd>
        </dl>
      </section>

      <section class="panel">
        <h2>Confluence</h2>
        <dl>
          <dt>Base URL</dt>
          <dd>{{ health.confluence_base_url }}</dd>
          <dt>Space</dt>
          <dd>{{ health.defaults.space_key ?? 'not set — publishing will fail' }}</dd>
        </dl>
      </section>

      <section class="panel">
        <h2>Refinement labels</h2>
        <p class="panel-hint">
          A story counts as refined when it carries one of these. Rename them via
          <code>REFINEMENT_DOR_LABELS</code> / <code>REFINEMENT_DOD_LABELS</code>.
        </p>
        <dl>
          <dt>Definition of Ready</dt>
          <dd>{{ health.dor_labels.join(', ') }}</dd>
          <dt>Definition of Done</dt>
          <dd>{{ health.dod_labels.join(', ') }}</dd>
        </dl>
      </section>

      <section class="panel">
        <h2>Cache</h2>
        <p class="panel-hint">
          Reports are cached for {{ health.cache.ttl_seconds }}s so the dashboard
          doesn't hammer Jira. Every page's Refresh button bypasses it.
        </p>
        <dl>
          <dt>Entries</dt>
          <dd>{{ health.cache.live }} live / {{ health.cache.entries }} stored</dd>
        </dl>
      </section>
    }
  `,
  styleUrls: ['./page.css'],
  styles: `
    dl {
      display: grid;
      grid-template-columns: minmax(9rem, 14rem) 1fr;
      gap: 0.4rem 1rem;
      margin: 0;
      font-size: 0.86rem;
    }
    dt { color: var(--text-muted); }
    dd { margin: 0; overflow-wrap: anywhere; }
    dd.ok { color: var(--ok); }
    dd.bad { color: var(--bad); }
    .hint { color: var(--warn); margin-left: 0.4rem; }
    code {
      background: var(--surface-raised);
      padding: 0.05rem 0.3rem;
      border-radius: 4px;
      font-size: 0.85em;
    }
  `,
})
export class SettingsPage {
  private readonly api = inject(Api);
  readonly state = inject(DashboardState);

  readonly cacheCleared = signal(false);

  clearCache(): void {
    this.api.clearCache().subscribe(() => {
      this.cacheCleared.set(true);
      this.state.bootstrap();
      setTimeout(() => this.cacheCleared.set(false), 2000);
    });
  }
}
