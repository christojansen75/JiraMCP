import { Component, computed, effect, inject, signal } from '@angular/core';

import { Api } from '../core/api';
import { createLoader } from '../core/loader';
import { PublishRequest, StaleReport } from '../core/models';
import { DashboardState } from '../core/state';
import { BarChart } from '../ui/charts';
import { ColumnDef, DataTable } from '../ui/data-table';
import { PublishButton } from '../ui/publish-button';
import { StatCard, humanDays } from '../ui/stat-card';
import { ErrorPanel, Loading, Warnings } from '../ui/states';

@Component({
  selector: 'app-quiet',
  imports: [BarChart, DataTable, ErrorPanel, Loading, PublishButton, StatCard, Warnings],
  template: `
    <header class="page-head">
      <div>
        <h1>Quiet work</h1>
        <p class="sub">
          Active issues nobody has commented on recently — the daily-update
          signal, before it becomes a surprise at the weekly review.
        </p>
      </div>
      <div class="actions">
        <button type="button" class="ghost" (click)="refresh()">Refresh</button>
        <app-publish-button [request]="publishRequest" />
      </div>
    </header>

    <section class="controls">
      <label>
        Quiet for more than
        <input
          type="number"
          min="0"
          step="0.5"
          [value]="quietDays()"
          (change)="quietDays.set(+$any($event.target).value)"
        />
        day(s)
      </label>
      <label>
        <input
          type="checkbox"
          [checked]="onlyInProgress()"
          (change)="onlyInProgress.set($any($event.target).checked)"
        />
        Only work that has actually started
      </label>
    </section>

    @if (loader.loading() && !loader.data()) {
      <app-loading message="Reading comments on each open issue…" />
    } @else if (loader.error(); as message) {
      <app-error [message]="message" />
    } @else if (report(); as data) {
      <app-warnings [warnings]="data.warnings" />

      <section class="cards">
        <app-stat-card
          label="Gone quiet"
          [value]="data.quiet"
          [suffix]="'/ ' + data.examined"
          [detail]="'no update in ' + data.quiet_days + ' day(s)'"
          [tone]="data.quiet ? 'warn' : 'ok'"
          [progress]="data.examined ? data.quiet / data.examined : 0"
        />
        <app-stat-card
          label="Longest silence"
          [value]="humanDays(longest())"
          detail="since the last comment"
          [tone]="(longest() ?? 0) > 3 ? 'bad' : null"
        />
        <app-stat-card
          label="Never commented"
          [value]="neverCommented()"
          detail="no comments at all"
          [tone]="neverCommented() ? 'warn' : 'ok'"
        />
      </section>

      @if (data.by_assignee.length) {
        <section class="panel">
          <h2>Quiet issues per person</h2>
          <p class="panel-hint">
            A high count is a prompt to ask, not a performance measure — someone
            may be heads-down, on leave, or blocked.
          </p>
          <app-bar-chart [data]="perPerson()" />
        </section>
      }

      <section class="panel">
        <h2>Issues</h2>
        <app-data-table
          [columns]="columns"
          [rows]="data.rows"
          unit="issue"
          csvName="quiet-work"
          searchPlaceholder="Search key, summary, assignee…"
          initialSort="days_since_comment"
          initialSortDirection="desc"
          emptyMessage="Everyone is posting updates. Nothing to chase."
        />
      </section>
    }
  `,
  styleUrl: './page.css',
})
export class QuietPage {
  private readonly api = inject(Api);
  private readonly state = inject(DashboardState);

  readonly loader = createLoader<StaleReport>();
  readonly report = this.loader.data;
  readonly humanDays = humanDays;

  readonly quietDays = signal(1);
  readonly onlyInProgress = signal(true);

  readonly columns: ColumnDef[] = [
    { key: 'key', label: 'Key', width: '7rem', href: (row) => row.url },
    { key: 'summary', label: 'Summary' },
    { key: 'assignee', label: 'Assignee', filterable: true, width: '10rem' },
    { key: 'status', label: 'Status', filterable: true, width: '9rem' },
    {
      key: 'days_since_comment',
      label: 'Silent for',
      numeric: true,
      width: '7rem',
      hint: 'Days since the most recent comment',
      format: (row) =>
        row.days_since_comment === null ? 'never commented' : humanDays(row.days_since_comment),
      value: (row) => row.days_since_comment ?? row.days_quiet,
      tone: (row) => {
        const days = row.days_since_comment ?? row.days_quiet;
        if (days >= 3) return 'bad';
        if (days >= 1.5) return 'warn';
        return null;
      },
    },
    {
      key: 'last_comment_author',
      label: 'Last comment by',
      filterable: true,
      width: '10rem',
      format: (row) => row.last_comment_author ?? '—',
    },
    { key: 'comment_count', label: 'Comments', numeric: true, width: '6rem' },
    {
      key: 'days_quiet',
      label: 'No activity for',
      numeric: true,
      width: '8rem',
      hint: 'Days since any comment or status change',
      format: (row) => humanDays(row.days_quiet),
      value: (row) => row.days_quiet,
    },
  ];

  readonly publishRequest = (): PublishRequest => ({
    kind: 'stale',
    sprint_id: this.state.sprintId() ?? undefined,
    quiet_days: this.quietDays(),
  });

  readonly longest = computed(() => {
    const rows = this.report()?.rows ?? [];
    if (!rows.length) return null;
    return Math.max(...rows.map((r) => r.days_since_comment ?? r.days_quiet));
  });

  readonly neverCommented = computed(
    () => (this.report()?.rows ?? []).filter((r) => r.comment_count === 0).length,
  );

  readonly perPerson = computed(() =>
    (this.report()?.by_assignee ?? []).map((entry) => ({
      label: entry.assignee,
      value: entry.quiet_issues,
    })),
  );

  constructor() {
    effect(() => {
      const sprintId = this.state.sprintId();
      const quietDays = this.quietDays();
      const onlyInProgress = this.onlyInProgress();
      if (sprintId === null) {
        this.loader.reset();
        return;
      }
      this.loader.load(this.api.stale({ sprintId, quietDays, onlyInProgress }));
    });
  }

  refresh(): void {
    const sprintId = this.state.sprintId();
    if (sprintId === null) return;
    this.loader.load(
      this.api.stale({
        sprintId,
        quietDays: this.quietDays(),
        onlyInProgress: this.onlyInProgress(),
        refresh: true,
      }),
    );
  }
}
