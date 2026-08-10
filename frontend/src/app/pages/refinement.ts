import { Component, computed, effect, inject, signal } from '@angular/core';

import { Api } from '../core/api';
import { createLoader } from '../core/loader';
import { PublishRequest, RefinementReport } from '../core/models';
import { DashboardState } from '../core/state';
import { ColumnDef, DataTable } from '../ui/data-table';
import { PublishButton } from '../ui/publish-button';
import { StatCard } from '../ui/stat-card';
import { ErrorPanel, Loading, Warnings } from '../ui/states';

const ALL_CHECKS = [
  { key: 'estimate', label: 'No estimate' },
  { key: 'dor', label: 'Missing DOR label' },
  { key: 'dod', label: 'Missing DOD label' },
  { key: 'description', label: 'Empty description' },
];

@Component({
  selector: 'app-refinement',
  imports: [DataTable, ErrorPanel, Loading, PublishButton, StatCard, Warnings],
  template: `
    <header class="page-head">
      <div>
        <h1>Refinement readiness</h1>
        <p class="sub">What product needs to fix before the next refinement session.</p>
      </div>
      <div class="actions">
        <button type="button" class="ghost" (click)="refresh()">Refresh</button>
        <app-publish-button [request]="publishRequest" />
      </div>
    </header>

    <section class="controls">
      <label>
        Scope
        <select [value]="scope()" (change)="scope.set($any($event.target).value)">
          <option value="backlog">Board backlog</option>
          <option value="sprint">Selected sprint</option>
        </select>
      </label>
      <span>Checks:</span>
      <div class="chips">
        @for (check of allChecks; track check.key) {
          <button
            type="button"
            class="chip"
            [attr.aria-pressed]="checks().includes(check.key)"
            (click)="toggleCheck(check.key)"
          >
            {{ check.label }}
          </button>
        }
      </div>
    </section>

    @if (loader.loading() && !loader.data()) {
      <app-loading message="Checking the backlog…" />
    } @else if (loader.error(); as message) {
      <app-error [message]="message" />
    } @else if (report(); as data) {
      <app-warnings [warnings]="data.warnings" />

      <section class="cards">
        <app-stat-card
          label="Not ready"
          [value]="data.not_ready"
          [suffix]="'/ ' + data.examined"
          detail="items needing work"
          [tone]="data.not_ready ? 'warn' : 'ok'"
          [progress]="data.examined ? data.not_ready / data.examined : 0"
        />
        @for (breakdown of reasonCounts(); track breakdown.reason) {
          <app-stat-card
            [label]="breakdown.reason"
            [value]="breakdown.count"
            detail="stories affected"
          />
        }
      </section>

      <section class="panel">
        <h2>Suggested attendees</h2>
        <p class="panel-hint">
          Assignees and reporters of the items below, most-affected first. These
          are the people who can actually answer questions in the session.
        </p>
        @if (data.attendees.length) {
          <ul class="attendees">
            @for (person of data.attendees; track person) {
              <li>{{ person }}</li>
            }
          </ul>
          <p class="panel-hint" style="margin-top:0.8rem">
            <button type="button" class="ghost" (click)="copyAttendees(data.attendees)">
              {{ copied() ? 'Copied' : 'Copy list' }}
            </button>
          </p>
        } @else {
          <p class="empty-note">Nothing to refine — no attendees needed.</p>
        }
      </section>

      <section class="panel">
        <h2>Stories needing refinement</h2>
        <app-data-table
          [columns]="columns"
          [rows]="data.rows"
          unit="story"
          unitPlural="stories"
          csvName="refinement-readiness"
          searchPlaceholder="Search key, summary, assignee…"
          emptyMessage="Everything in scope is ready. Enjoy it."
        />
      </section>
    }
  `,
  styleUrl: './page.css',
})
export class RefinementPage {
  private readonly api = inject(Api);
  private readonly state = inject(DashboardState);

  readonly loader = createLoader<RefinementReport>();
  readonly report = this.loader.data;
  readonly allChecks = ALL_CHECKS;

  readonly scope = signal<'backlog' | 'sprint'>('backlog');
  readonly checks = signal<string[]>(['estimate', 'dor', 'dod']);
  readonly copied = signal(false);

  readonly columns: ColumnDef[] = [
    { key: 'key', label: 'Key', width: '7rem', href: (row) => row.url },
    { key: 'summary', label: 'Summary' },
    { key: 'issue_type', label: 'Type', filterable: true, width: '6rem' },
    { key: 'status', label: 'Status', filterable: true, width: '9rem' },
    { key: 'assignee', label: 'Assignee', filterable: true, width: '10rem' },
    { key: 'reporter', label: 'Reporter', filterable: true, width: '10rem' },
    { key: 'story_points', label: 'Points', numeric: true, width: '5rem' },
    {
      key: 'reasons',
      label: 'Needs',
      width: '16rem',
      format: (row) => row.reasons.join(', '),
      value: (row) => row.reasons.length,
      tone: (row) => (row.reasons.length > 1 ? 'bad' : 'warn'),
    },
  ];

  readonly publishRequest = (): PublishRequest => ({
    kind: 'refinement',
    scope: this.scope(),
    sprint_id: this.scope() === 'sprint' ? (this.state.sprintId() ?? undefined) : undefined,
    checks: this.checks(),
  });

  readonly reasonCounts = computed(() => {
    const counts = new Map<string, number>();
    for (const row of this.report()?.rows ?? []) {
      for (const reason of row.reasons) {
        counts.set(reason, (counts.get(reason) ?? 0) + 1);
      }
    }
    return [...counts.entries()]
      .map(([reason, count]) => ({ reason, count }))
      .sort((a, b) => b.count - a.count);
  });

  constructor() {
    effect(() => {
      const scope = this.scope();
      const sprintId = this.state.sprintId();
      const checks = this.checks();
      if (!checks.length) {
        this.loader.reset();
        return;
      }
      if (scope === 'sprint' && sprintId === null) {
        this.loader.reset();
        return;
      }
      this.loader.load(
        this.api.refinement({
          scope,
          sprintId: scope === 'sprint' ? sprintId! : undefined,
          checks,
        }),
      );
    });
  }

  toggleCheck(key: string): void {
    const current = this.checks();
    this.checks.set(
      current.includes(key) ? current.filter((c) => c !== key) : [...current, key],
    );
  }

  copyAttendees(attendees: string[]): void {
    navigator.clipboard?.writeText(attendees.join('; ')).then(() => {
      this.copied.set(true);
      setTimeout(() => this.copied.set(false), 2000);
    });
  }

  refresh(): void {
    this.loader.load(
      this.api.refinement({
        scope: this.scope(),
        sprintId: this.scope() === 'sprint' ? (this.state.sprintId() ?? undefined) : undefined,
        checks: this.checks(),
        refresh: true,
      }),
    );
  }
}
