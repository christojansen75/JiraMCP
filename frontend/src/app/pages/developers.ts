import { Component, computed, effect, inject } from '@angular/core';

import { Api } from '../core/api';
import { createLoader } from '../core/loader';
import { DeveloperHistory, PublishRequest } from '../core/models';
import { DashboardState } from '../core/state';
import { BarChart } from '../ui/charts';
import { ColumnDef, DataTable } from '../ui/data-table';
import { PublishButton } from '../ui/publish-button';
import { humanHours } from '../ui/stat-card';
import { ErrorPanel, Loading, Warnings } from '../ui/states';

@Component({
  selector: 'app-developers',
  imports: [BarChart, DataTable, ErrorPanel, Loading, PublishButton, Warnings],
  template: `
    <header class="page-head">
      <div>
        <h1>Developer sprint history</h1>
        <p class="sub">
          One row per developer per sprint — sort or filter any column, unlike
          the static tables Confluence gives you.
        </p>
      </div>
      <div class="actions">
        <button type="button" class="ghost" (click)="refresh()">Refresh</button>
        <app-publish-button [request]="publishRequest" />
      </div>
    </header>

    <section class="panel">
      <h2>Sprints to compare</h2>
      <p class="panel-hint">Pick 2–5. Each one pulls full changelogs, so more is slower.</p>
      <div class="chips">
        @for (sprint of selectableSprints(); track sprint.id) {
          <button
            type="button"
            class="chip"
            [attr.aria-pressed]="isSelected(sprint.id)"
            (click)="state.toggleCompare(sprint.id)"
          >
            {{ sprint.name }}
          </button>
        }
      </div>
    </section>

    @if (!state.compareSprintIds().length) {
      <p class="empty-note">Select at least one sprint above.</p>
    } @else if (loader.loading() && !loader.data()) {
      <app-loading message="Pulling changelogs for every issue…" />
    } @else if (loader.error(); as message) {
      <app-error [message]="message" />
    } @else if (report(); as data) {
      <app-warnings [warnings]="data.warnings" />

      <section class="panel">
        <h2>Per developer, per sprint</h2>
        <app-data-table
          [columns]="columns"
          [rows]="data.rows"
          unit="row"
          csvName="developer-history"
          searchPlaceholder="Search developer or sprint…"
          initialSort="developer"
          emptyMessage="No assigned work in the selected sprints."
        />
      </section>

      <div class="grid">
        <section class="panel">
          <h2>Throughput</h2>
          <app-bar-chart
            [data]="throughput()"
            [legend]="true"
            primaryLabel="Completed"
            secondaryLabel="Assigned"
          />
        </section>
        <section class="panel">
          <h2>Average cycle time</h2>
          <p class="panel-hint">
            First move to In Progress until done, averaged per developer across
            the selected sprints. Lower is faster, not better — read it with the
            carry-over column.
          </p>
          <app-bar-chart [data]="cycleTimes()" emptyMessage="Nothing completed yet." />
        </section>
      </div>
    }
  `,
  styleUrl: './page.css',
})
export class DevelopersPage {
  private readonly api = inject(Api);
  readonly state = inject(DashboardState);

  readonly loader = createLoader<DeveloperHistory>();
  readonly report = this.loader.data;

  readonly selectableSprints = computed(() =>
    this.state.sprints().filter((s) => s.state !== 'future').slice(0, 12),
  );

  readonly columns: ColumnDef[] = [
    { key: 'developer', label: 'Developer', filterable: true, width: '12rem' },
    { key: 'sprint', label: 'Sprint', filterable: true, width: '10rem' },
    {
      key: 'tickets_completed',
      label: 'Completed',
      numeric: true,
      tone: () => 'ok',
      bar: (row) => (row.tickets_total ? row.tickets_completed / row.tickets_total : 0),
    },
    {
      key: 'tickets_carried_over',
      label: 'Carried over',
      numeric: true,
      hint: 'In the sprint but not done at sprint close',
      tone: (row) => (row.tickets_carried_over > row.tickets_completed ? 'bad' : null),
    },
    { key: 'points_completed', label: 'Points', numeric: true },
    {
      key: 'avg_in_progress_hours',
      label: 'Avg in progress',
      numeric: true,
      format: (row) => humanHours(row.avg_in_progress_hours),
      value: (row) => row.avg_in_progress_hours,
    },
    {
      key: 'avg_cycle_time_hours',
      label: 'Avg cycle time',
      numeric: true,
      format: (row) => humanHours(row.avg_cycle_time_hours),
      value: (row) => row.avg_cycle_time_hours,
    },
    {
      key: 'avg_lead_time_hours',
      label: 'Avg lead time',
      numeric: true,
      hint: 'Created until done',
      format: (row) => humanHours(row.avg_lead_time_hours),
      value: (row) => row.avg_lead_time_hours,
    },
  ];

  readonly publishRequest = (): PublishRequest => ({
    kind: 'developer_history',
    sprint_ids: this.state.compareSprintIds(),
  });

  /** Totals per developer across every selected sprint. */
  private readonly perDeveloper = computed(() => {
    const totals = new Map<
      string,
      { assigned: number; completed: number; cycle: number[] }
    >();
    for (const row of this.report()?.rows ?? []) {
      const entry = totals.get(row.developer) ?? { assigned: 0, completed: 0, cycle: [] };
      entry.assigned += row.tickets_total;
      entry.completed += row.tickets_completed;
      if (row.avg_cycle_time_hours !== null) entry.cycle.push(row.avg_cycle_time_hours);
      totals.set(row.developer, entry);
    }
    return totals;
  });

  readonly throughput = computed(() =>
    [...this.perDeveloper().entries()]
      .map(([label, entry]) => ({
        label,
        value: entry.assigned,
        secondary: entry.completed,
        hint: `${entry.completed} of ${entry.assigned} completed`,
      }))
      .sort((a, b) => (b.secondary ?? 0) - (a.secondary ?? 0)),
  );

  readonly cycleTimes = computed(() =>
    [...this.perDeveloper().entries()]
      .filter(([, entry]) => entry.cycle.length > 0)
      .map(([label, entry]) => {
        const mean = entry.cycle.reduce((sum, v) => sum + v, 0) / entry.cycle.length;
        return {
          label,
          value: Math.round(mean * 10) / 10,
          hint: `${humanHours(mean)} average across ${entry.cycle.length} sprint(s)`,
        };
      })
      .sort((a, b) => b.value - a.value),
  );

  constructor() {
    effect(() => {
      const ids = this.state.compareSprintIds();
      if (!ids.length) {
        this.loader.reset();
        return;
      }
      this.loader.load(this.api.developerHistory(ids));
    });
  }

  isSelected(sprintId: number): boolean {
    return this.state.compareSprintIds().includes(sprintId);
  }

  refresh(): void {
    const ids = this.state.compareSprintIds();
    if (ids.length) this.loader.load(this.api.developerHistory(ids, { refresh: true }));
  }
}
