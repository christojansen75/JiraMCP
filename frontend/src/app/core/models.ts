/** Shapes returned by the FastAPI backend (src/jira_confluence_mcp/api.py). */

export interface Health {
  ok: boolean;
  error?: string;
  user?: string;
  jira_base_url: string;
  confluence_base_url: string;
  deployment: 'cloud' | 'server';
  story_points_field?: string | null;
  defaults: {
    project_key: string | null;
    board_id: number | null;
    space_key: string | null;
  };
  dor_labels: string[];
  dod_labels: string[];
  cache: { entries: number; live: number; ttl_seconds: number };
}

export interface Board {
  id: number;
  name: string;
  type: string;
}

export interface Sprint {
  id: number;
  name: string;
  state: 'active' | 'closed' | 'future' | string;
  start: string | null;
  end: string | null;
  completed: string | null;
  board_id: number | null;
}

export interface BurndownPoint {
  date: string;
  remaining_issues: number;
  remaining_points: number;
  ideal_points: number;
}

export interface SprintTotals {
  issues: number;
  completed: number;
  in_progress: number;
  to_do: number;
  carried_over: number;
  unassigned: number;
  unestimated: number;
  points_total: number;
  points_completed: number;
  points_remaining: number;
  completion_ratio: number | null;
  points_ratio: number | null;
  elapsed_ratio: number | null;
  days_remaining: number | null;
}

export interface AssigneeLoad {
  assignee: string;
  total: number;
  completed: number;
  in_progress: number;
  points: number;
}

export interface SprintHealth {
  sprint: Sprint;
  generated_at: string;
  totals: SprintTotals;
  by_status: { status: string; count: number }[];
  by_category: {
    to_do: number;
    in_progress: number;
    done: number;
    unknown: number;
  };
  by_assignee: AssigneeLoad[];
  burndown: BurndownPoint[];
  issues: IssueMetrics[];
  markdown: string;
  warnings: string[];
}

export interface IssueMetrics {
  key: string;
  summary: string;
  issue_type: string;
  status: string;
  status_category: string;
  assignee: string;
  story_points: number | null;
  completed: boolean;
  completed_at: string | null;
  carried_over: boolean;
  in_progress_hours: number | null;
  cycle_time_hours: number | null;
  lead_time_hours: number | null;
  url: string;
}

export interface SprintIssueRow {
  key: string;
  summary: string;
  issue_type: string;
  assignee: string;
  story_points: number | null;
  status: string;
  status_category: string;
  url: string;
}

export interface SprintIssuesReport {
  sprint: Sprint;
  filter: string;
  count: number;
  rows: SprintIssueRow[];
  columns: string[];
  markdown: string;
  warnings: string[];
}

export interface DeveloperRow {
  developer: string;
  sprint_id: number;
  sprint: string;
  tickets_total: number;
  tickets_completed: number;
  tickets_carried_over: number;
  points_completed: number;
  points_total: number;
  avg_in_progress_hours: number | null;
  avg_cycle_time_hours: number | null;
  avg_lead_time_hours: number | null;
  issue_keys: string[];
}

export interface DeveloperHistory {
  sprints: Sprint[];
  columns: string[];
  rows: DeveloperRow[];
  markdown: string;
  warnings: string[];
}

export interface RefinementRow {
  key: string;
  summary: string;
  issue_type: string;
  status: string;
  assignee: string;
  reporter: string;
  story_points: number | null;
  labels: string[];
  reasons: string[];
  url: string;
}

export interface RefinementReport {
  scope: string;
  checks: string[];
  examined: number;
  not_ready: number;
  rows: RefinementRow[];
  attendees: string[];
  markdown: string;
  warnings: string[];
}

export interface StaleRow {
  key: string;
  summary: string;
  status: string;
  assignee: string;
  story_points: number | null;
  days_quiet: number;
  days_since_comment: number | null;
  comment_count: number;
  last_comment_at: string | null;
  last_comment_author: string | null;
  last_change_at: string | null;
  url: string;
}

export interface StaleReport {
  scope: string;
  quiet_days: number;
  examined: number;
  quiet: number;
  rows: StaleRow[];
  by_assignee: { assignee: string; quiet_issues: number }[];
  markdown: string;
  warnings: string[];
}

export type PublishKind =
  | 'sprint_health'
  | 'sprint_issues'
  | 'developer_history'
  | 'refinement'
  | 'stale';

export interface PublishRequest {
  kind: PublishKind;
  sprint_id?: number;
  sprint_ids?: number[];
  board_id?: number;
  project_key?: string;
  scope?: 'backlog' | 'sprint';
  checks?: string[];
  statuses?: string[];
  quiet_days?: number;
  table_style?: 'plain' | 'table-filter';
  title?: string;
  space_key?: string;
  parent_page_id?: string;
}

export interface PublishResult {
  action: 'created' | 'updated';
  id: string;
  title: string;
  url: string;
  space: string;
}
