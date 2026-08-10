import { HttpClient, HttpParams } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { Observable } from 'rxjs';

import {
  Board,
  DeveloperHistory,
  Health,
  PublishRequest,
  PublishResult,
  RefinementReport,
  Sprint,
  SprintHealth,
  SprintIssuesReport,
  StaleReport,
} from './models';

/** Everything the dashboard knows how to ask the backend. */
@Injectable({ providedIn: 'root' })
export class Api {
  private readonly http = inject(HttpClient);
  private readonly base = '/api';

  health(): Observable<Health> {
    return this.http.get<Health>(`${this.base}/health`);
  }

  boards(projectKey?: string): Observable<Board[]> {
    return this.http.get<Board[]>(`${this.base}/boards`, {
      params: params({ project_key: projectKey }),
    });
  }

  sprints(boardId?: number, state = 'active,closed,future'): Observable<Sprint[]> {
    return this.http.get<Sprint[]>(`${this.base}/sprints`, {
      params: params({ board_id: boardId, state }),
    });
  }

  sprintHealth(sprintId: number, refresh = false): Observable<SprintHealth> {
    return this.http.get<SprintHealth>(`${this.base}/sprints/${sprintId}/health`, {
      params: params({ refresh }),
    });
  }

  sprintIssues(
    sprintId: number,
    options: { statuses?: string[]; statusCategories?: string[]; refresh?: boolean } = {},
  ): Observable<SprintIssuesReport> {
    return this.http.get<SprintIssuesReport>(
      `${this.base}/sprints/${sprintId}/issues`,
      {
        params: params({
          statuses: options.statuses?.join(','),
          status_categories: options.statusCategories?.join(','),
          refresh: options.refresh,
        }),
      },
    );
  }

  developerHistory(
    sprintIds: number[],
    options: { includeUnassigned?: boolean; refresh?: boolean } = {},
  ): Observable<DeveloperHistory> {
    return this.http.get<DeveloperHistory>(`${this.base}/developer-history`, {
      params: params({
        sprint_ids: sprintIds.join(','),
        include_unassigned: options.includeUnassigned,
        refresh: options.refresh,
      }),
    });
  }

  refinement(options: {
    boardId?: number;
    scope?: 'backlog' | 'sprint';
    sprintId?: number;
    checks?: string[];
    refresh?: boolean;
  }): Observable<RefinementReport> {
    return this.http.get<RefinementReport>(`${this.base}/refinement`, {
      params: params({
        board_id: options.boardId,
        scope: options.scope,
        sprint_id: options.sprintId,
        checks: options.checks?.join(','),
        refresh: options.refresh,
      }),
    });
  }

  stale(options: {
    sprintId?: number;
    quietDays?: number;
    onlyInProgress?: boolean;
    refresh?: boolean;
  }): Observable<StaleReport> {
    return this.http.get<StaleReport>(`${this.base}/stale`, {
      params: params({
        sprint_id: options.sprintId,
        quiet_days: options.quietDays,
        only_in_progress: options.onlyInProgress,
        refresh: options.refresh,
      }),
    });
  }

  publish(request: PublishRequest): Observable<PublishResult> {
    return this.http.post<PublishResult>(`${this.base}/publish`, request);
  }

  clearCache(): Observable<{ cleared: boolean }> {
    return this.http.post<{ cleared: boolean }>(`${this.base}/cache/clear`, {});
  }
}

/** Drop undefined/empty values so we never send `?board_id=undefined`. */
function params(values: Record<string, unknown>): HttpParams {
  let result = new HttpParams();
  for (const [key, value] of Object.entries(values)) {
    if (value === undefined || value === null || value === '') continue;
    result = result.set(key, String(value));
  }
  return result;
}
