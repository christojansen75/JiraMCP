import { ComponentFixture, TestBed } from '@angular/core/testing';

import { ColumnDef, DataTable } from './data-table';

interface Row {
  developer: string;
  sprint: string;
  completed: number;
  cycle: number | null;
  url: string;
}

const ROWS: Row[] = [
  { developer: 'Ada Lovelace', sprint: 'Sprint 1', completed: 3, cycle: 40, url: 'https://j/A' },
  { developer: 'grace hopper', sprint: 'Sprint 2', completed: 10, cycle: null, url: 'https://j/B' },
  { developer: 'Alan Turing', sprint: 'Sprint 1', completed: 7, cycle: 12, url: 'https://j/C' },
];

const COLUMNS: ColumnDef[] = [
  { key: 'developer', label: 'Developer', filterable: true, href: (r) => r.url },
  { key: 'sprint', label: 'Sprint', filterable: true },
  { key: 'completed', label: 'Completed', numeric: true },
  {
    key: 'cycle',
    label: 'Cycle',
    numeric: true,
    format: (r: Row) => (r.cycle === null ? '—' : `${r.cycle}h`),
  },
];

describe('DataTable', () => {
  let fixture: ComponentFixture<DataTable>;
  let table: DataTable;

  beforeEach(async () => {
    await TestBed.configureTestingModule({ imports: [DataTable] }).compileComponents();
    fixture = TestBed.createComponent(DataTable);
    fixture.componentRef.setInput('columns', COLUMNS);
    fixture.componentRef.setInput('rows', ROWS);
    table = fixture.componentInstance;
    fixture.detectChanges();
  });

  const names = () => table.visible().map((r) => r.developer);

  it('shows every row before filtering', () => {
    expect(table.visible().length).toBe(3);
  });

  it('sorts text case-insensitively', () => {
    table.toggleSort('developer');
    expect(names()).toEqual(['Ada Lovelace', 'Alan Turing', 'grace hopper']);
  });

  it('reverses on a second click of the same column', () => {
    table.toggleSort('developer');
    table.toggleSort('developer');
    expect(names()).toEqual(['grace hopper', 'Alan Turing', 'Ada Lovelace']);
  });

  it('sorts numbers largest-first by default, because that is the useful end', () => {
    table.toggleSort('completed');
    expect(table.visible().map((r) => r.completed)).toEqual([10, 7, 3]);
  });

  it('keeps missing values last whichever way it is sorted', () => {
    table.toggleSort('cycle');
    expect(table.visible().at(-1)?.cycle).toBeNull();
    table.toggleSort('cycle');
    expect(table.visible().at(-1)?.cycle).toBeNull();
  });

  it('searches across formatted text, not just raw fields', () => {
    table.query.set('12h');
    expect(names()).toEqual(['Alan Turing']);
  });

  it('search is case-insensitive', () => {
    table.query.set('ADA');
    expect(names()).toEqual(['Ada Lovelace']);
  });

  it('filters by an exact column value', () => {
    table.setFacet('sprint', 'Sprint 1');
    expect(names().sort()).toEqual(['Ada Lovelace', 'Alan Turing']);
  });

  it('combines a facet with the search box', () => {
    table.setFacet('sprint', 'Sprint 1');
    table.query.set('turing');
    expect(names()).toEqual(['Alan Turing']);
  });

  it('offers each distinct value as a facet option', () => {
    expect(table.facetOptions()['sprint']).toEqual(['Sprint 1', 'Sprint 2']);
  });

  it('clears every filter at once', () => {
    table.setFacet('sprint', 'Sprint 1');
    table.query.set('ada');
    expect(table.hasFilters()).toBe(true);
    table.clearFilters();
    expect(table.hasFilters()).toBe(false);
    expect(table.visible().length).toBe(3);
  });

  it('renders missing values as a dash rather than blank or "null"', () => {
    const cycleColumn = COLUMNS[3];
    expect(table.display(cycleColumn, ROWS[1])).toBe('—');
  });

  it('builds links from the column definition', () => {
    expect(table.hrefOf(COLUMNS[0], ROWS[0])).toBe('https://j/A');
    expect(table.hrefOf(COLUMNS[1], ROWS[0])).toBeNull();
  });

  it('clamps bar fractions into 0..1', () => {
    const column: ColumnDef = { key: 'x', label: 'X', bar: () => 4 };
    expect(table.barOf(column, ROWS[0])).toBe(1);
    expect(table.barOf({ ...column, bar: () => -2 }, ROWS[0])).toBe(0);
    expect(table.barOf({ key: 'x', label: 'X' }, ROWS[0])).toBeNull();
  });

  it('pluralises the unit label, with an override for irregular words', () => {
    expect(table.plural()).toBe('rows');
    fixture.componentRef.setInput('unit', 'story');
    fixture.componentRef.setInput('unitPlural', 'stories');
    expect(table.plural()).toBe('stories');
  });

  it('renders one row per visible record', () => {
    table.setFacet('sprint', 'Sprint 1');
    fixture.detectChanges();
    const bodyRows = (fixture.nativeElement as HTMLElement).querySelectorAll('tbody tr');
    expect(bodyRows.length).toBe(2);
  });

  it('shows an empty state when everything is filtered out', () => {
    fixture.componentRef.setInput('emptyMessage', 'Nothing here');
    table.query.set('zzzz');
    fixture.detectChanges();
    const empty = (fixture.nativeElement as HTMLElement).querySelector('tr.empty');
    expect(empty?.textContent).toContain('Nothing here');
  });
});
