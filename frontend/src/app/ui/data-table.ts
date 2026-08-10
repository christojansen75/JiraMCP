import { Component, computed, input, signal } from '@angular/core';

export type Tone = 'ok' | 'warn' | 'bad' | 'muted' | null;

export interface ColumnDef {
  key: string;
  label: string;
  /** Right-align and sort numerically. */
  numeric?: boolean;
  /** Render a dropdown of distinct values above the table. */
  filterable?: boolean;
  width?: string;
  hint?: string;
  /** Display text. Defaults to the raw value. */
  format?: (row: any) => string;
  /** Sort/filter key. Defaults to the raw value. */
  value?: (row: any) => string | number | null;
  /** Render the cell as a link. */
  href?: (row: any) => string | null;
  /** Colour the cell. */
  tone?: (row: any) => Tone;
  /** 0..1 — draws a proportional bar behind the value. */
  bar?: (row: any) => number | null;
}

type SortDirection = 'asc' | 'desc';

/**
 * The sortable, filterable table Confluence can't give us.
 *
 * Generic over plain objects: pass column definitions describing how to
 * read, format, sort and colour each field.
 */
@Component({
  selector: 'app-data-table',
  template: `
    <div class="table-tools">
      <input
        type="search"
        class="search"
        [placeholder]="searchPlaceholder()"
        [value]="query()"
        (input)="query.set($any($event.target).value)"
      />

      @for (column of filterableColumns(); track column.key) {
        <label class="facet">
          <span>{{ column.label }}</span>
          <select
            [value]="facetValue(column.key)"
            (change)="setFacet(column.key, $any($event.target).value)"
          >
            <option value="">All</option>
            @for (option of facetOptions()[column.key]; track option) {
              <option [value]="option">{{ option }}</option>
            }
          </select>
        </label>
      }

      <span class="spacer"></span>
      <span class="count">
        {{ visible().length }}
        @if (visible().length !== rows().length) {
          <span class="muted">of {{ rows().length }}</span>
        }
        {{ visible().length === 1 ? unit() : plural() }}
      </span>
      @if (rows().length) {
        <button type="button" class="ghost" (click)="exportCsv()">Export CSV</button>
      }
      @if (hasFilters()) {
        <button type="button" class="ghost" (click)="clearFilters()">Clear</button>
      }
    </div>

    <div class="table-scroll">
      <table>
        <thead>
          <tr>
            @for (column of columns(); track column.key) {
              <th
                [style.width]="column.width"
                [class.numeric]="column.numeric"
                [class.sorted]="sortKey() === column.key"
                [title]="column.hint ?? 'Sort by ' + column.label"
                (click)="toggleSort(column.key)"
              >
                {{ column.label }}
                @if (sortKey() === column.key) {
                  <span class="arrow">{{ sortDirection() === 'asc' ? '▲' : '▼' }}</span>
                }
              </th>
            }
          </tr>
        </thead>
        <tbody>
          @for (row of visible(); track trackRow(row, $index)) {
            <tr>
              @for (column of columns(); track column.key) {
                <td [class.numeric]="column.numeric" [attr.data-tone]="toneOf(column, row)">
                  @if (barOf(column, row); as fraction) {
                    <span class="bar" [style.width.%]="fraction * 100"></span>
                  }
                  @if (hrefOf(column, row); as link) {
                    <a [href]="link" target="_blank" rel="noopener noreferrer">
                      {{ display(column, row) }}
                    </a>
                  } @else {
                    <span>{{ display(column, row) }}</span>
                  }
                </td>
              }
            </tr>
          } @empty {
            <tr class="empty">
              <td [attr.colspan]="columns().length">{{ emptyMessage() }}</td>
            </tr>
          }
        </tbody>
      </table>
    </div>
  `,
  styleUrl: './data-table.css',
})
export class DataTable {
  readonly columns = input.required<ColumnDef[]>();
  readonly rows = input.required<readonly any[]>();
  readonly unit = input('row');
  /** Override when adding "s" is wrong ("story" -> "stories"). */
  readonly unitPlural = input('');
  readonly searchPlaceholder = input('Filter…');
  readonly emptyMessage = input('Nothing to show.');
  readonly initialSort = input<string | null>(null);
  readonly initialSortDirection = input<SortDirection>('asc');
  readonly csvName = input('export');

  readonly query = signal('');
  readonly facets = signal<Record<string, string | undefined>>({});
  private readonly userSortKey = signal<string | null>(null);
  private readonly userSortDirection = signal<SortDirection | null>(null);

  readonly sortKey = computed(() => this.userSortKey() ?? this.initialSort());
  readonly sortDirection = computed(
    () => this.userSortDirection() ?? this.initialSortDirection(),
  );

  readonly plural = computed(() => this.unitPlural() || `${this.unit()}s`);

  readonly filterableColumns = computed(() =>
    this.columns().filter((column) => column.filterable),
  );

  readonly facetOptions = computed(() => {
    const options: Record<string, string[]> = {};
    for (const column of this.filterableColumns()) {
      const distinct = new Set<string>();
      for (const row of this.rows()) {
        const value = this.sortValue(column, row);
        if (value !== null && value !== undefined && value !== '') {
          distinct.add(String(value));
        }
      }
      options[column.key] = [...distinct].sort((a, b) => a.localeCompare(b));
    }
    return options;
  });

  readonly visible = computed(() => {
    const needle = this.query().trim().toLowerCase();
    const facets = this.facets();
    const columns = this.columns();

    let result = this.rows().filter((row) => {
      for (const [key, wanted] of Object.entries(facets)) {
        if (!wanted) continue;
        const column = columns.find((c) => c.key === key);
        if (!column) continue;
        if (String(this.sortValue(column, row) ?? '') !== wanted) return false;
      }
      if (!needle) return true;
      return columns.some((column) =>
        this.display(column, row).toLowerCase().includes(needle),
      );
    });

    const key = this.sortKey();
    if (key) {
      const column = columns.find((c) => c.key === key);
      if (column) {
        const direction = this.sortDirection() === 'asc' ? 1 : -1;
        result = [...result].sort((a, b) => {
          const left = this.sortValue(column, a);
          const right = this.sortValue(column, b);
          // Missing values sink to the bottom in *both* directions, so
          // flipping the sort never fills the top with blanks.
          const leftMissing = isMissing(left);
          const rightMissing = isMissing(right);
          if (leftMissing || rightMissing) {
            return leftMissing && rightMissing ? 0 : leftMissing ? 1 : -1;
          }
          return direction * this.compare(column, left, right);
        });
      }
    }
    return result;
  });

  readonly hasFilters = computed(
    () => !!this.query() || Object.values(this.facets()).some(Boolean),
  );

  toggleSort(key: string): void {
    if (this.sortKey() === key) {
      this.userSortDirection.set(this.sortDirection() === 'asc' ? 'desc' : 'asc');
    } else {
      this.userSortKey.set(key);
      const column = this.columns().find((c) => c.key === key);
      // Numbers are most useful biggest-first; text A-Z.
      this.userSortDirection.set(column?.numeric ? 'desc' : 'asc');
    }
  }

  facetValue(key: string): string {
    return this.facets()[key] ?? '';
  }

  setFacet(key: string, value: string): void {
    this.facets.set({ ...this.facets(), [key]: value });
  }

  clearFilters(): void {
    this.query.set('');
    this.facets.set({});
  }

  display(column: ColumnDef, row: any): string {
    if (column.format) return column.format(row);
    const value = row?.[column.key];
    if (value === null || value === undefined || value === '') return '—';
    return String(value);
  }

  hrefOf(column: ColumnDef, row: any): string | null {
    return column.href?.(row) ?? null;
  }

  toneOf(column: ColumnDef, row: any): Tone {
    return column.tone?.(row) ?? null;
  }

  barOf(column: ColumnDef, row: any): number | null {
    const value = column.bar?.(row);
    if (value === null || value === undefined || Number.isNaN(value)) return null;
    return Math.max(0, Math.min(1, value));
  }

  trackRow(row: any, index: number): unknown {
    return row?.key ?? row?.developer ?? row?.assignee ?? index;
  }

  exportCsv(): void {
    const columns = this.columns();
    const header = columns.map((c) => csvCell(c.label)).join(',');
    const body = this.visible()
      .map((row) => columns.map((c) => csvCell(this.display(c, row))).join(','))
      .join('\n');
    // BOM so Excel opens UTF-8 correctly — team leads live in Excel.
    const blob = new Blob([`﻿${header}\n${body}`], {
      type: 'text/csv;charset=utf-8;',
    });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = `${this.csvName()}-${new Date().toISOString().slice(0, 10)}.csv`;
    anchor.click();
    URL.revokeObjectURL(url);
  }

  private sortValue(column: ColumnDef, row: any): string | number | null {
    if (column.value) return column.value(row);
    const raw = row?.[column.key];
    return raw === undefined ? null : raw;
  }

  private compare(
    column: ColumnDef,
    left: string | number,
    right: string | number,
  ): number {
    if (column.numeric) return Number(left) - Number(right);
    return String(left).localeCompare(String(right), undefined, {
      numeric: true,
      sensitivity: 'base',
    });
  }
}

function isMissing(
  value: string | number | null | undefined,
): value is null | undefined | '' {
  return value === null || value === undefined || value === '';
}

function csvCell(value: string): string {
  const text = value === '—' ? '' : value;
  return /[",\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}
