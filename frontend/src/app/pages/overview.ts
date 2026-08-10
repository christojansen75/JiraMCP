import { Component, computed, effect, inject } from '@angular/core';

import { Api } from '../core/api';
import { createLoader } from '../core/loader';
import { PublishRequest, SprintHealth } from '../core/models';
import { DashboardState } from '../core/state';
import { BarChart, BurndownChart, SegmentBar } from '../ui/charts';
import { ColumnDef, DataTable } from '../ui/data-table';
import { PublishButton } from '../ui/publish-button';
import { StatCard, humanHours, percent } from '../ui/stat-card';
import { ErrorPanel, Loading, Warnings } from '../ui/states';

@Component({
  selector: 'app-overview',
  imports: [
    BarChart,
    BurndownChart,
    DataTable,
    ErrorPanel,
    Loading,
    PublishButton,
    SegmentBar,
    StatCard,
    Warnings,
  ],
  template: `
    @if (loader.loading() && !loader.data()) {
      <app-loading message="Reading the sprint and its changelogs…" />
    } @else if (loader.error(); as message) {
      <app-error message="{{ message }}" hint="Check the API is running and the sprint id is valid." />
    } @else if (report(); as data) {
      <header class="page-head">
        <div>
          <h1>{{ data.sprint.name }}</h1>
          <p class="sub">
            <span class="state">{{ data.sprint.state }}</span> ·
            @if (data.totals.days_remaining !== null && data.sprint.state === 'active') {
              {{ data.totals.days_remaining }} day(s) left ·
            }
            {{ data.totals.issues }} issue(s)
          </p>
        </div>
        <div class="actions">
          <button type="button" class="ghost" (click)="refresh()">Refresh</button>
          <app-publish-button [request]="publishRequest" />
        </div>
      </header>

      <app-warnings [warnings]="data.warnings" />

      <section class="cards">
        <app-stat-card
          label="Issues done"
          [value]="data.totals.completed"
          [suffix]="'/ ' + data.totals.issues"
          [detail]="percent(data.totals.completion_ratio) + ' complete'"
          [progress]="data.totals.completion_ratio"
          [marker]="data.totals.elapsed_ratio"
          markerLabel="Time elapsed"
          [tone]="pace()"
        />
        <app-stat-card
          label="Points done"
          [value]="data.totals.points_completed"
          [suffix]="'/ ' + data.totals.points_total"
          [detail]="data.totals.points_remaining + ' remaining'"
          [progress]="data.totals.points_ratio"
          [marker]="data.totals.elapsed_ratio"
          markerLabel="Time elapsed"
        />
        <app-stat-card
          label="At risk"
          [value]="data.totals.carried_over"
          detail="not done yet"
          [tone]="data.totals.carried_over > data.totals.completed ? 'warn' : null"
        />
        <app-stat-card
          label="Unassigned"
          [value]="data.totals.unassigned"
          detail="no owner"
          [tone]="data.totals.unassigned ? 'warn' : 'ok'"
        />
        <app-stat-card
          label="Unestimated"
          [value]="data.totals.unestimated"
          detail="no story points"
          [tone]="data.totals.unestimated ? 'warn' : 'ok'"
        />
      </section>

      <div class="grid">
        <section class="panel">
          <h2>Burndown</h2>
          <p class="panel-hint">
            Rebuilt from the changelog, so it agrees with every other number here.
            Issues created mid-sprint show up as the line going back up.
          </p>
          <app-burndown-chart [points]="data.burndown" />
        </section>

        <section class="panel">
          <h2>Where the work sits</h2>
          <app-segment-bar [segments]="segments()" />
          <h3>Load per person</h3>
          <app-bar-chart
            [data]="assigneeBars()"
            [legend]="true"
            primaryLabel="Done"
            secondaryLabel="Assigned"
            emptyMessage="Nobody has work in this sprint."
          />
        </section>
      </div>

      <section class="panel">
        <h2>Issues</h2>
        <app-data-table
          [columns]="columns"
          [rows]="data.issues"
          unit="issue"
          csvName="sprint-issues"
          searchPlaceholder="Search key, summary, assignee…"
          initialSort="status"
          emptyMessage="This sprint has no issues."
        />
      </section>
    } @else {
      <app-error message="Pick a sprint to get started." title="No sprint selected" />
    }
  `,
  styleUrl: './page.css',
})
export class OverviewPage {
  private readonly api = inject(Api);
  private readonly state = inject(DashboardState);

  readonly loader = createLoader<SprintHealth>();
  readonly report = this.loader.data;
  readonly percent = percent;

  readonly columns: ColumnDef[] = [
    {
      key: 'key',
      label: 'Key',
      width: '7rem',
      href: (row) => row.url,
    },
    { key: 'summary', label: 'Summary' },
    { key: 'issue_type', label: 'Type', filterable: true, width: '7rem' },
    { key: 'assignee', label: 'Assignee', filterable: true, width: '10rem' },
    {
      key: 'status',
      label: 'Status',
      filterable: true,
      width: '9rem',
      tone: (row) =>
        row.status_category === 'done'
          ? 'ok'
          : row.status_category === 'indeterminate'
            ? null
            : 'muted',
    },
    { key: 'story_points', label: 'Points', numeric: true, width: '5rem' },
    {
      key: 'in_progress_hours',
      label: 'In progress',
      numeric: true,
      width: '7rem',
      hint: 'Calendar time spent in In Progress statuses',
      format: (row) => humanHours(row.in_progress_hours),
      value: (row) => row.in_progress_hours,
    },
    {
      key: 'cycle_time_hours',
      label: 'Cycle time',
      numeric: true,
      width: '7rem',
      hint: 'First moved to In Progress until done',
      format: (row) => humanHours(row.cycle_time_hours),
      value: (row) => row.cycle_time_hours,
    },
  ];

  readonly publishRequest = (): PublishRequest => ({
    kind: 'sprint_health',
    sprint_id: this.state.sprintId() ?? undefined,
  });

  readonly segments = computed(() => {
    const data = this.report();
    if (!data) return [];
    return [
      { label: 'To do', count: data.by_category.to_do, tone: 'todo' as const },
      { label: 'In progress', count: data.by_category.in_progress, tone: 'progress' as const },
      { label: 'Done', count: data.by_category.done, tone: 'done' as const },
      { label: 'Unmapped', count: data.by_category.unknown, tone: 'unknown' as const },
    ];
  });

  readonly assigneeBars = computed(() =>
    (this.report()?.by_assignee ?? []).map((entry) => ({
      label: entry.assignee,
      value: entry.total,
      secondary: entry.completed,
      hint: `${entry.completed} of ${entry.total} done · ${entry.points} points`,
    })),
  );

  /** Is delivery keeping up with the clock? */
  readonly pace = computed((): 'ok' | 'warn' | 'bad' | null => {
    const totals = this.report()?.totals;
    if (!totals || totals.completion_ratio === null || totals.elapsed_ratio === null) {
      return null;
    }
    const gap = totals.completion_ratio - totals.elapsed_ratio;
    if (gap >= -0.05) return 'ok';
    if (gap >= -0.2) return 'warn';
    return 'bad';
  });

  constructor() {
    effect(() => {
      const sprintId = this.state.sprintId();
      if (sprintId === null) {
        this.loader.reset();
        return;
      }
      this.loader.load(this.api.sprintHealth(sprintId));
    });
  }

  refresh(): void {
    const sprintId = this.state.sprintId();
    if (sprintId !== null) this.loader.load(this.api.sprintHealth(sprintId, true));
  }
}
