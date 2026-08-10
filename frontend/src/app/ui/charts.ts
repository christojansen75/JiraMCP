import { Component, computed, input } from '@angular/core';

import { BurndownPoint } from '../core/models';

const WIDTH = 720;
const HEIGHT = 220;
const PAD = { top: 16, right: 16, bottom: 28, left: 40 };

/**
 * Burndown: actual remaining points against the ideal straight line,
 * reconstructed from the changelog rather than Jira's own chart, so it
 * matches the numbers everywhere else in this dashboard.
 */
@Component({
  selector: 'app-burndown-chart',
  template: `
    @if (points().length < 2) {
      <p class="empty">Not enough sprint history yet to draw a burndown.</p>
    } @else {
      <svg [attr.viewBox]="viewBox" role="img" [attr.aria-label]="ariaLabel()">
        @for (tick of yTicks(); track tick.value) {
          <line class="grid" [attr.x1]="pad.left" [attr.x2]="width - pad.right"
                [attr.y1]="tick.y" [attr.y2]="tick.y" />
          <text class="axis" [attr.x]="pad.left - 6" [attr.y]="tick.y + 4"
                text-anchor="end">{{ tick.value }}</text>
        }
        <polyline class="ideal" [attr.points]="idealPath()" />
        <polyline class="actual" [attr.points]="actualPath()" />
        @for (dot of dots(); track dot.date) {
          <circle class="dot" [attr.cx]="dot.x" [attr.cy]="dot.y" r="3">
            <title>{{ dot.date }} — {{ dot.remaining }} points remaining</title>
          </circle>
        }
        @for (label of xLabels(); track label.date) {
          <text class="axis" [attr.x]="label.x" [attr.y]="height - 8"
                text-anchor="middle">{{ label.text }}</text>
        }
      </svg>
      <p class="legend">
        <span class="key actual"></span> Remaining
        <span class="key ideal"></span> Ideal
      </p>
    }
  `,
  styles: `
    :host { display: block; }
    svg { width: 100%; height: auto; overflow: visible; }
    .grid { stroke: var(--border-subtle); stroke-width: 1; }
    .axis { fill: var(--text-muted); font-size: 10px; }
    .ideal {
      fill: none;
      stroke: var(--text-muted);
      stroke-width: 1.5;
      stroke-dasharray: 4 4;
      opacity: 0.6;
    }
    .actual {
      fill: none;
      stroke: var(--accent);
      stroke-width: 2.5;
      stroke-linejoin: round;
      stroke-linecap: round;
    }
    .dot { fill: var(--accent); }
    .empty { color: var(--text-muted); font-size: 0.85rem; margin: 1rem 0; }
    .legend {
      display: flex;
      align-items: center;
      gap: 0.4rem;
      font-size: 0.75rem;
      color: var(--text-muted);
      margin: 0.4rem 0 0;
    }
    .key { width: 14px; height: 3px; border-radius: 2px; display: inline-block; }
    .key.actual { background: var(--accent); }
    .key.ideal { background: var(--text-muted); opacity: 0.6; }
    .legend .key:not(:first-child) { margin-left: 0.8rem; }
  `,
})
export class BurndownChart {
  readonly points = input.required<BurndownPoint[]>();

  readonly width = WIDTH;
  readonly height = HEIGHT;
  readonly pad = PAD;
  readonly viewBox = `0 0 ${WIDTH} ${HEIGHT}`;

  private readonly max = computed(() =>
    Math.max(
      1,
      ...this.points().map((p) => Math.max(p.remaining_points, p.ideal_points)),
    ),
  );

  readonly ariaLabel = computed(() => {
    const series = this.points();
    const last = series.at(-1);
    return `Burndown over ${series.length} days, ${last?.remaining_points ?? 0} points remaining`;
  });

  readonly yTicks = computed(() => {
    const max = this.max();
    const step = niceStep(max);
    const ticks: { value: number; y: number }[] = [];
    for (let value = 0; value <= max + 0.001; value += step) {
      ticks.push({ value: Math.round(value), y: this.y(value) });
    }
    return ticks;
  });

  readonly xLabels = computed(() => {
    const series = this.points();
    const every = Math.max(1, Math.ceil(series.length / 7));
    const last = series.length - 1;
    return series
      .map((point, index) => ({ point, index }))
      .filter(({ index }) => index % every === 0 || index === last)
      // Drop a penultimate tick that would collide with the final one.
      .filter(({ index }, position, kept) => {
        const next = kept[position + 1];
        return !next || next.index - index > every / 2;
      })
      .map(({ point, index }) => ({
        date: point.date,
        x: this.x(index),
        text: point.date.slice(5),
      }));
  });

  readonly dots = computed(() =>
    this.points().map((point, index) => ({
      date: point.date,
      remaining: point.remaining_points,
      x: this.x(index),
      y: this.y(point.remaining_points),
    })),
  );

  readonly actualPath = computed(() =>
    this.points()
      .map((point, index) => `${this.x(index)},${this.y(point.remaining_points)}`)
      .join(' '),
  );

  readonly idealPath = computed(() =>
    this.points()
      .map((point, index) => `${this.x(index)},${this.y(point.ideal_points)}`)
      .join(' '),
  );

  private x(index: number): number {
    const count = Math.max(1, this.points().length - 1);
    return PAD.left + (index / count) * (WIDTH - PAD.left - PAD.right);
  }

  private y(value: number): number {
    const usable = HEIGHT - PAD.top - PAD.bottom;
    return PAD.top + usable - (value / this.max()) * usable;
  }
}

export interface BarDatum {
  label: string;
  value: number;
  secondary?: number;
  hint?: string;
}

/**
 * Horizontal bars — used for per-developer load, where the labels are
 * names and a vertical bar chart would be unreadable.
 */
@Component({
  selector: 'app-bar-chart',
  template: `
    @if (!data().length) {
      <p class="empty">{{ emptyMessage() }}</p>
    } @else {
      <ul>
        @for (item of data(); track item.label) {
          <li [title]="item.hint ?? ''">
            <span class="label">{{ item.label }}</span>
            <span class="track">
              @if (item.secondary !== undefined) {
                <span class="fill secondary" [style.width.%]="width(item.value)"></span>
                <span class="fill primary" [style.width.%]="width(item.secondary)"></span>
              } @else {
                <span class="fill primary" [style.width.%]="width(item.value)"></span>
              }
            </span>
            <span class="value">
              @if (item.secondary !== undefined) {
                {{ item.secondary }}<span class="of">/{{ item.value }}</span>
              } @else {
                {{ item.value }}
              }
            </span>
          </li>
        }
      </ul>
      @if (legend()) {
        <p class="legend">
          <span class="key primary"></span> {{ primaryLabel() }}
          <span class="key secondary"></span> {{ secondaryLabel() }}
        </p>
      }
    }
  `,
  styles: `
    :host { display: block; }
    ul { list-style: none; margin: 0; padding: 0; display: grid; gap: 0.4rem; }
    li {
      display: grid;
      grid-template-columns: minmax(6rem, 10rem) 1fr auto;
      align-items: center;
      gap: 0.6rem;
      font-size: 0.82rem;
    }
    .label {
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
      color: var(--text-muted);
    }
    .track {
      position: relative;
      height: 14px;
      border-radius: 4px;
      background: var(--border-subtle);
      overflow: hidden;
    }
    .fill {
      position: absolute;
      inset: 0 auto 0 0;
      border-radius: 4px;
    }
    .fill.secondary { background: var(--accent-soft); }
    .fill.primary { background: var(--accent); }
    .value { font-variant-numeric: tabular-nums; min-width: 3.5rem; text-align: right; }
    .of { color: var(--text-muted); }
    .empty { color: var(--text-muted); font-size: 0.85rem; }
    .legend {
      display: flex;
      align-items: center;
      gap: 0.4rem;
      font-size: 0.75rem;
      color: var(--text-muted);
      margin: 0.6rem 0 0;
    }
    .key { width: 10px; height: 10px; border-radius: 3px; display: inline-block; }
    .key.primary { background: var(--accent); }
    .key.secondary { background: var(--accent-soft); }
    .legend .key:not(:first-child) { margin-left: 0.8rem; }
  `,
})
export class BarChart {
  readonly data = input.required<BarDatum[]>();
  readonly emptyMessage = input('No data.');
  readonly legend = input(false);
  readonly primaryLabel = input('Done');
  readonly secondaryLabel = input('Total');

  private readonly max = computed(() =>
    Math.max(1, ...this.data().map((d) => Math.max(d.value, d.secondary ?? 0))),
  );

  width(value: number): number {
    return (value / this.max()) * 100;
  }
}

export interface Segment {
  label: string;
  count: number;
  tone: 'todo' | 'progress' | 'done' | 'unknown';
}

/** Single stacked bar for the to do / in progress / done split. */
@Component({
  selector: 'app-segment-bar',
  template: `
    <div class="bar" role="img" [attr.aria-label]="ariaLabel()">
      @for (segment of visible(); track segment.label) {
        <span
          [class]="'seg ' + segment.tone"
          [style.width.%]="share(segment.count) * 100"
          [title]="segment.label + ': ' + segment.count"
        ></span>
      }
    </div>
    <ul class="legend">
      @for (segment of segments(); track segment.label) {
        <li>
          <span [class]="'key ' + segment.tone"></span>{{ segment.label }}
          <strong>{{ segment.count }}</strong>
        </li>
      }
    </ul>
  `,
  styles: `
    :host { display: block; }
    .bar {
      display: flex;
      height: 12px;
      border-radius: 999px;
      overflow: hidden;
      background: var(--border-subtle);
    }
    .seg { display: block; height: 100%; }
    .seg.todo { background: var(--text-muted); opacity: 0.45; }
    .seg.progress { background: var(--accent); }
    .seg.done { background: var(--ok); }
    .seg.unknown { background: var(--warn); }
    .legend {
      list-style: none;
      margin: 0.6rem 0 0;
      padding: 0;
      display: flex;
      flex-wrap: wrap;
      gap: 0.9rem;
      font-size: 0.78rem;
      color: var(--text-muted);
    }
    .legend li { display: inline-flex; align-items: center; gap: 0.35rem; }
    .legend strong { color: var(--text); font-variant-numeric: tabular-nums; }
    .key { width: 10px; height: 10px; border-radius: 3px; display: inline-block; }
    .key.todo { background: var(--text-muted); opacity: 0.45; }
    .key.progress { background: var(--accent); }
    .key.done { background: var(--ok); }
    .key.unknown { background: var(--warn); }
  `,
})
export class SegmentBar {
  readonly segments = input.required<Segment[]>();

  readonly visible = computed(() => this.segments().filter((s) => s.count > 0));
  private readonly total = computed(() =>
    this.segments().reduce((sum, s) => sum + s.count, 0),
  );

  readonly ariaLabel = computed(() =>
    this.segments()
      .map((s) => `${s.label} ${s.count}`)
      .join(', '),
  );

  share(count: number): number {
    const total = this.total();
    return total ? count / total : 0;
  }
}

function niceStep(max: number): number {
  const raw = max / 4;
  const magnitude = Math.pow(10, Math.floor(Math.log10(Math.max(raw, 1))));
  for (const multiple of [1, 2, 2.5, 5, 10]) {
    const step = multiple * magnitude;
    if (step >= raw) return step;
  }
  return magnitude * 10;
}
