import { Injectable, computed, effect, inject, signal } from '@angular/core';

import { Api } from './api';
import { Board, Health, Sprint } from './models';

const STORAGE_KEY = 'jcmcp.selection';

interface StoredSelection {
  boardId?: number;
  sprintId?: number;
  compareSprintIds?: number[];
}

/**
 * Board/sprint selection shared by every page, so switching tabs keeps
 * your context. Persisted to localStorage — a team lead reopening the
 * dashboard should land on the same sprint they were looking at.
 */
@Injectable({ providedIn: 'root' })
export class DashboardState {
  private readonly api = inject(Api);

  readonly health = signal<Health | null>(null);
  readonly healthError = signal<string | null>(null);
  readonly boards = signal<Board[]>([]);
  readonly sprints = signal<Sprint[]>([]);
  readonly loading = signal(false);

  readonly boardId = signal<number | null>(null);
  readonly sprintId = signal<number | null>(null);
  /** Sprints selected for the multi-sprint developer comparison. */
  readonly compareSprintIds = signal<number[]>([]);

  readonly sprint = computed(
    () => this.sprints().find((s) => s.id === this.sprintId()) ?? null,
  );
  readonly activeSprint = computed(
    () => this.sprints().find((s) => s.state === 'active') ?? null,
  );
  readonly closedSprints = computed(() =>
    this.sprints().filter((s) => s.state === 'closed'),
  );
  readonly connected = computed(() => this.health()?.ok === true);

  constructor() {
    this.restore();
    effect(() => {
      const selection: StoredSelection = {
        boardId: this.boardId() ?? undefined,
        sprintId: this.sprintId() ?? undefined,
        compareSprintIds: this.compareSprintIds(),
      };
      localStorage.setItem(STORAGE_KEY, JSON.stringify(selection));
    });
  }

  /** Called once at startup by the shell. */
  bootstrap(): void {
    this.loading.set(true);
    this.api.health().subscribe({
      next: (health) => {
        this.health.set(health);
        this.healthError.set(health.ok ? null : (health.error ?? 'Jira unreachable'));
        if (this.boardId() === null && health.defaults.board_id !== null) {
          this.boardId.set(health.defaults.board_id);
        }
        this.loadBoards();
        this.loadSprints();
      },
      error: (err) => {
        this.loading.set(false);
        this.healthError.set(describe(err));
      },
    });
  }

  loadBoards(): void {
    this.api.boards().subscribe({
      next: (boards) => this.boards.set(boards),
      error: () => this.boards.set([]),
    });
  }

  loadSprints(): void {
    const board = this.boardId();
    if (board === null) {
      this.loading.set(false);
      return;
    }
    this.loading.set(true);
    this.api.sprints(board).subscribe({
      next: (sprints) => {
        this.sprints.set(sprints);
        this.loading.set(false);
        if (!sprints.some((s) => s.id === this.sprintId())) {
          const preferred = sprints.find((s) => s.state === 'active') ?? sprints[0];
          this.sprintId.set(preferred?.id ?? null);
        }
        if (this.compareSprintIds().length === 0) {
          this.compareSprintIds.set(defaultComparison(sprints));
        }
      },
      error: (err) => {
        this.loading.set(false);
        this.healthError.set(describe(err));
      },
    });
  }

  selectBoard(boardId: number): void {
    this.boardId.set(boardId);
    this.sprintId.set(null);
    this.compareSprintIds.set([]);
    this.loadSprints();
  }

  toggleCompare(sprintId: number): void {
    const current = this.compareSprintIds();
    this.compareSprintIds.set(
      current.includes(sprintId)
        ? current.filter((id) => id !== sprintId)
        : [...current, sprintId].slice(-5),
    );
  }

  private restore(): void {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      if (!raw) return;
      const stored = JSON.parse(raw) as StoredSelection;
      if (stored.boardId) this.boardId.set(stored.boardId);
      if (stored.sprintId) this.sprintId.set(stored.sprintId);
      if (stored.compareSprintIds?.length) {
        this.compareSprintIds.set(stored.compareSprintIds);
      }
    } catch {
      localStorage.removeItem(STORAGE_KEY);
    }
  }
}

/** The active sprint plus the two most recent closed ones. */
function defaultComparison(sprints: Sprint[]): number[] {
  const active = sprints.filter((s) => s.state === 'active').slice(0, 1);
  const closed = sprints.filter((s) => s.state === 'closed').slice(0, 2);
  return [...closed, ...active].map((s) => s.id);
}

export function describe(error: unknown): string {
  const err = error as { status?: number; error?: { detail?: string }; message?: string };
  if (err?.error?.detail) return err.error.detail;
  if (err?.status === 0) {
    return 'Cannot reach the API. Is it running? (python -m jira_confluence_mcp.api)';
  }
  if (err?.status) return `${err.status}: ${err.message ?? 'request failed'}`;
  return err?.message ?? 'Something went wrong';
}
