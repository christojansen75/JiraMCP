import { Component, computed, input } from '@angular/core';

/** A single headline number with optional sub-label and progress bar. */
@Component({
  selector: 'app-stat-card',
  template: `
    <article class="card" [attr.data-tone]="tone()">
      <h3>{{ label() }}</h3>
      <p class="value">
        {{ value() }}
        @if (suffix()) {
          <span class="suffix">{{ suffix() }}</span>
        }
      </p>
      @if (detail()) {
        <p class="detail">{{ detail() }}</p>
      }
      @if (progress() !== null) {
        <div class="track" [attr.aria-label]="label()">
          <div class="fill" [style.width.%]="(progress() ?? 0) * 100"></div>
          @if (marker() !== null) {
            <div class="marker" [style.left.%]="(marker() ?? 0) * 100" [title]="markerLabel()"></div>
          }
        </div>
      }
    </article>
  `,
  styles: `
    .card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 0.9rem 1rem;
      display: flex;
      flex-direction: column;
      gap: 0.15rem;
      min-width: 0;
    }
    h3 {
      margin: 0;
      font-size: 0.72rem;
      font-weight: 600;
      letter-spacing: 0.04em;
      text-transform: uppercase;
      color: var(--text-muted);
    }
    .value {
      margin: 0;
      font-size: 1.7rem;
      font-weight: 650;
      line-height: 1.15;
      font-variant-numeric: tabular-nums;
    }
    .suffix {
      font-size: 0.9rem;
      font-weight: 500;
      color: var(--text-muted);
      margin-left: 0.15rem;
    }
    .detail {
      margin: 0;
      font-size: 0.78rem;
      color: var(--text-muted);
    }
    .card[data-tone='ok'] .value { color: var(--ok); }
    .card[data-tone='warn'] .value { color: var(--warn); }
    .card[data-tone='bad'] .value { color: var(--bad); }
    .track {
      position: relative;
      margin-top: 0.5rem;
      height: 6px;
      border-radius: 999px;
      background: var(--border-subtle);
      overflow: visible;
    }
    .fill {
      height: 100%;
      border-radius: 999px;
      background: var(--accent);
      transition: width 200ms ease;
    }
    .card[data-tone='ok'] .fill { background: var(--ok); }
    .card[data-tone='warn'] .fill { background: var(--warn); }
    .card[data-tone='bad'] .fill { background: var(--bad); }
    .marker {
      position: absolute;
      top: -3px;
      width: 2px;
      height: 12px;
      background: var(--text);
      opacity: 0.55;
      border-radius: 1px;
    }
  `,
})
export class StatCard {
  readonly label = input.required<string>();
  readonly value = input.required<string | number>();
  readonly suffix = input('');
  readonly detail = input('');
  /** 0..1 fills the bar. */
  readonly progress = input<number | null>(null);
  /** 0..1 draws a reference tick — used for "time elapsed" against progress. */
  readonly marker = input<number | null>(null);
  readonly markerLabel = input('reference');
  readonly tone = input<'ok' | 'warn' | 'bad' | null>(null);
}

/** Percentage helper shared by the pages. */
export function percent(value: number | null | undefined): string {
  if (value === null || value === undefined) return '—';
  return `${Math.round(value * 100)}%`;
}

/** Hours -> "3.5h" / "2.1d", because 61.4 hours means nothing at a glance. */
export function humanHours(hours: number | null | undefined): string {
  if (hours === null || hours === undefined) return '—';
  if (hours < 1) return `${Math.round(hours * 60)}m`;
  if (hours < 48) return `${hours.toFixed(1)}h`;
  return `${(hours / 24).toFixed(1)}d`;
}

export function humanDays(days: number | null | undefined): string {
  if (days === null || days === undefined) return '—';
  if (days < 1) return `${Math.round(days * 24)}h`;
  return `${days.toFixed(1)}d`;
}
