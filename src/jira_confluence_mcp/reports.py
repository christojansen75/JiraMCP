"""Report builders: fetch from Atlassian, compute, render.

Each builder returns a plain dict so the MCP tool layer stays thin. Every
report carries three views of the same data:

* ``rows``      – structured, for a future front end / database sync
* ``markdown``  – for reading in chat
* ``confluence``– storage format, ready to hand to ``publish_confluence_page``
"""

from __future__ import annotations

import asyncio
from collections import Counter
from typing import Any, Callable, Iterable, Sequence

from .atlassian import AtlassianClient
from .metrics import (
    UNKNOWN,
    IssueMetrics,
    issue_metrics,
    rollup_by_developer,
    sprint_window,
)
from . import render

_ISSUE_FIELDS = [
    "summary",
    "status",
    "assignee",
    "reporter",
    "issuetype",
    "labels",
    "created",
    "resolutiondate",
    "priority",
]

_CHANGELOG_CONCURRENCY = 6


def _quote_list(values: Iterable[str]) -> str:
    return ", ".join('"' + str(v).replace('"', '\\"') + '"' for v in values)


async def _category_resolver(
    client: AtlassianClient,
) -> tuple[Callable[[str], str], set[str]]:
    categories = await client.status_categories()
    unmapped: set[str] = set()

    def category_of(name: str) -> str:
        key = (name or "").lower()
        found = categories.get(key)
        if found is None:
            if name:
                unmapped.add(name)
            return UNKNOWN
        return found

    return category_of, unmapped


async def _hydrate_changelogs(
    client: AtlassianClient, issues: Sequence[dict[str, Any]]
) -> dict[str, list[dict[str, Any]]]:
    """Return full changelog histories per issue key.

    ``expand=changelog`` inlines at most 100 entries; long-lived issues need
    the paginated endpoint, so top those up (and only those).
    """
    result: dict[str, list[dict[str, Any]]] = {}
    needs_full: list[str] = []
    for issue in issues:
        key = str(issue.get("key", ""))
        changelog = issue.get("changelog") or {}
        histories = changelog.get("histories") or []
        total = changelog.get("total")
        result[key] = histories
        if isinstance(total, int) and total > len(histories):
            needs_full.append(key)

    if not needs_full:
        return result

    semaphore = asyncio.Semaphore(_CHANGELOG_CONCURRENCY)

    async def fetch(key: str) -> None:
        async with semaphore:
            result[key] = await client.get_changelog(key)

    await asyncio.gather(*(fetch(key) for key in needs_full))
    return result


# --------------------------------------------------------------------------
# 1. Sprint issues
# --------------------------------------------------------------------------


async def sprint_issues_report(
    client: AtlassianClient,
    sprint_id: int,
    *,
    statuses: Sequence[str] | None = None,
    status_categories: Sequence[str] | None = None,
    project_key: str | None = None,
    table_style: str = "plain",
) -> dict[str, Any]:
    sprint = await client.get_sprint(sprint_id)
    points_field = await client.story_points_field()
    category_of, unmapped = await _category_resolver(client)

    clauses: list[str] = []
    if project_key:
        clauses.append(f"project = {project_key}")
    if statuses:
        clauses.append(f"status in ({_quote_list(statuses)})")
    if status_categories:
        clauses.append(f"statusCategory in ({_quote_list(status_categories)})")
    jql = " AND ".join(clauses) if clauses else None

    fields = list(_ISSUE_FIELDS) + ([points_field] if points_field else [])
    issues = await client.get_sprint_issues(sprint_id, jql=jql, fields=fields)

    as_of = sprint_window(sprint)
    rows = []
    for issue in issues:
        metrics = issue_metrics(
            issue,
            as_of=as_of,
            category_of=category_of,
            story_points_field=points_field,
            browse_base=client.settings.jira_base_url,
            histories=[],  # no changelog needed for this view
        )
        rows.append(
            {
                "key": metrics.key,
                "summary": metrics.summary,
                "issue_type": metrics.issue_type,
                "assignee": metrics.assignee,
                "story_points": metrics.story_points,
                "status": metrics.status,
                "status_category": metrics.status_category,
                "url": metrics.url,
            }
        )
    rows.sort(key=lambda r: (r["status"], r["assignee"], r["key"]))

    headers = ["Key", "Summary", "Type", "Assignee", "Story points", "Status"]
    table_rows = [
        [r["key"], r["summary"], r["issue_type"], r["assignee"], r["story_points"], r["status"]]
        for r in rows
    ]
    sprint_name = str(sprint.get("name") or f"Sprint {sprint_id}")
    title = f"Sprint issues — {sprint_name}"
    filter_note = _describe_filter(statuses, status_categories, project_key)

    body = render.page_body(
        title,
        [
            render.paragraph(
                f"{len(rows)} issue(s) in {sprint_name} "
                f"(state: {sprint.get('state', 'unknown')}). Filter: {filter_note}."
            ),
            render.styled_table(
                headers,
                table_rows,
                style=table_style,
                links={0: f"{client.settings.jira_base_url}/browse/{{value}}"},
            ),
        ],
        source="get_sprint_issues",
    )

    return {
        "sprint": sprint_summary(sprint),
        "filter": filter_note,
        "count": len(rows),
        "story_points_field": points_field,
        "rows": rows,
        "columns": headers,
        "markdown": f"### {title}\n\n{render.markdown_table(headers, table_rows)}",
        "confluence": body,
        "warnings": _warnings(unmapped, points_field),
    }


def _describe_filter(
    statuses: Sequence[str] | None,
    status_categories: Sequence[str] | None,
    project_key: str | None,
) -> str:
    parts = []
    if project_key:
        parts.append(f"project {project_key}")
    if statuses:
        parts.append("status in " + ", ".join(statuses))
    if status_categories:
        parts.append("category in " + ", ".join(status_categories))
    return "; ".join(parts) if parts else "all issues in sprint"


def sprint_summary(sprint: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": sprint.get("id"),
        "name": sprint.get("name"),
        "state": sprint.get("state"),
        "start": sprint.get("startDate"),
        "end": sprint.get("endDate"),
        "completed": sprint.get("completeDate"),
        "board_id": sprint.get("originBoardId"),
    }


def _warnings(unmapped: set[str], points_field: str | None) -> list[str]:
    warnings: list[str] = []
    if unmapped:
        warnings.append(
            "Statuses not found in this instance's status list (treated as "
            f"'unknown' for metrics): {', '.join(sorted(unmapped))}"
        )
    if not points_field:
        warnings.append(
            "No story points field resolved — set JIRA_STORY_POINTS_FIELD to the "
            "custom field id used on this instance."
        )
    return warnings


# --------------------------------------------------------------------------
# 2. Developer sprint history
# --------------------------------------------------------------------------


async def developer_sprint_history(
    client: AtlassianClient,
    sprint_ids: Sequence[int],
    *,
    include_unassigned: bool = False,
    include_issue_detail: bool = False,
    table_style: str = "plain",
) -> dict[str, Any]:
    points_field = await client.story_points_field()
    category_of, unmapped = await _category_resolver(client)
    fields = list(_ISSUE_FIELDS) + ([points_field] if points_field else [])

    async def load(sprint_id: int) -> tuple[dict[str, Any], list[IssueMetrics]]:
        sprint = await client.get_sprint(sprint_id)
        issues = await client.get_sprint_issues(
            sprint_id, fields=fields, expand="changelog"
        )
        histories = await _hydrate_changelogs(client, issues)
        as_of = sprint_window(sprint)
        metrics = [
            issue_metrics(
                issue,
                as_of=as_of,
                category_of=category_of,
                story_points_field=points_field,
                browse_base=client.settings.jira_base_url,
                histories=histories.get(str(issue.get("key", "")), []),
            )
            for issue in issues
        ]
        return sprint, metrics

    loaded = await asyncio.gather(*(load(sid) for sid in sprint_ids))
    stats = rollup_by_developer(loaded, include_unassigned=include_unassigned)

    headers = [
        "Developer",
        "Sprint",
        "Completed",
        "Carried over",
        "Points completed",
        "Avg in progress (h)",
        "Avg cycle time (h)",
        "Avg lead time (h)",
    ]
    table_rows = [
        [
            s.developer,
            s.sprint_name,
            s.tickets_completed,
            s.tickets_carried_over,
            round(s.points_completed, 1),
            s.avg_in_progress_hours,
            s.avg_cycle_time_hours,
            s.avg_lead_time_hours,
        ]
        for s in stats
    ]

    sprint_names = [str(sprint.get("name") or sprint.get("id")) for sprint, _ in loaded]
    title = "Developer sprint history — " + ", ".join(sprint_names)
    sections = [
        render.paragraph(
            "One row per developer per sprint. Developer is a column (not a "
            "table per person) so the table can be sorted and filtered."
        ),
        render.styled_table(
            headers, table_rows, style=table_style, default_column="Developer"
        ),
        render.heading(2, "How these numbers are derived"),
        render.bullet_list(
            [
                "Completed = the issue was in a Done-category status at sprint "
                "close (or now, for an active sprint). Re-opened issues do not count.",
                "Carried over = everything in the sprint that was not completed.",
                "Avg in progress = calendar hours spent in In Progress-category "
                "statuses, averaged over that developer's issues in the sprint.",
                "Cycle time = first entry into an In Progress-category status "
                "until completion. Lead time = issue created until completion.",
                "Grouping uses the issue's current assignee, so reassigned work "
                "is credited to whoever holds it now.",
            ]
        ),
    ]
    if include_issue_detail:
        detail_headers = [
            "Key",
            "Sprint",
            "Assignee",
            "Status",
            "Completed",
            "In progress (h)",
            "Cycle (h)",
            "Lead (h)",
        ]
        detail_rows = [
            [
                m.key,
                str(sprint.get("name") or sprint.get("id")),
                m.assignee,
                m.status,
                "yes" if m.completed else "no",
                m.in_progress_hours,
                m.cycle_time_hours,
                m.lead_time_hours,
            ]
            for sprint, metrics in loaded
            for m in metrics
        ]
        sections.append(render.heading(2, "Issue detail"))
        sections.append(
            render.styled_table(
                detail_headers,
                detail_rows,
                style=table_style,
                links={0: f"{client.settings.jira_base_url}/browse/{{value}}"},
            )
        )

    result: dict[str, Any] = {
        "sprints": [sprint_summary(sprint) for sprint, _ in loaded],
        "columns": headers,
        "rows": [s.as_dict() for s in stats],
        "markdown": f"### {title}\n\n{render.markdown_table(headers, table_rows)}",
        "confluence": render.page_body(
            title, sections, source="get_developer_sprint_history"
        ),
        "warnings": _warnings(unmapped, points_field),
    }
    if include_issue_detail:
        result["issues"] = [
            dict(m.as_dict(), sprint_id=sprint.get("id"))
            for sprint, metrics in loaded
            for m in metrics
        ]
    return result


# --------------------------------------------------------------------------
# 3. Refinement readiness
# --------------------------------------------------------------------------

_CHECKS = ("estimate", "dor", "dod", "description")


async def refinement_readiness_report(
    client: AtlassianClient,
    *,
    board_id: int | None = None,
    project_key: str | None = None,
    sprint_id: int | None = None,
    scope: str = "backlog",
    checks: Sequence[str] = ("estimate", "dor", "dod"),
    issue_types: Sequence[str] | None = None,
    limit: int = 200,
    table_style: str = "plain",
) -> dict[str, Any]:
    settings = client.settings
    unknown = [c for c in checks if c not in _CHECKS]
    if unknown:
        raise ValueError(
            f"unknown check(s) {unknown}; supported: {', '.join(_CHECKS)}"
        )

    points_field = await client.story_points_field()
    category_of, unmapped = await _category_resolver(client)
    types = tuple(issue_types or settings.refinement_issue_types)
    fields = list(_ISSUE_FIELDS) + ["description"] + ([points_field] if points_field else [])

    if scope == "sprint":
        if sprint_id is None:
            raise ValueError("scope='sprint' requires sprint_id")
        sprint = await client.get_sprint(sprint_id)
        jql = f"issuetype in ({_quote_list(types)})" if types else None
        issues = await client.get_sprint_issues(sprint_id, jql=jql, fields=fields)
        scope_label = f"sprint {sprint.get('name') or sprint_id}"
    elif scope == "backlog":
        sprint = None
        if board_id is not None:
            jql = f"issuetype in ({_quote_list(types)})" if types else None
            issues = await client.get_board_backlog(board_id, jql=jql, fields=fields)
            scope_label = f"board {board_id} backlog"
        else:
            if not project_key:
                raise ValueError(
                    "scope='backlog' requires board_id or project_key "
                    "(or set JIRA_BOARD_ID / JIRA_PROJECT_KEY)"
                )
            jql = (
                f"project = {project_key} AND statusCategory != Done "
                f"AND issuetype in ({_quote_list(types)}) ORDER BY Rank ASC"
            )
            issues = await client.search_issues(jql, fields=fields, limit=limit)
            scope_label = f"project {project_key} backlog"
    else:
        raise ValueError("scope must be 'backlog' or 'sprint'")

    issues = issues[:limit]
    dor = {label.lower() for label in settings.dor_labels}
    dod = {label.lower() for label in settings.dod_labels}

    rows: list[dict[str, Any]] = []
    people: Counter[str] = Counter()
    for issue in issues:
        f = issue.get("fields") or {}
        labels = {str(label).lower() for label in (f.get("labels") or [])}
        points = f.get(points_field) if points_field else None
        reasons: list[str] = []
        if "estimate" in checks and not _has_estimate(points):
            reasons.append("no estimate")
        if "dor" in checks and not (labels & dor):
            reasons.append("missing DOR label")
        if "dod" in checks and not (labels & dod):
            reasons.append("missing DOD label")
        if "description" in checks and not _has_text(f.get("description")):
            reasons.append("empty description")
        if not reasons:
            continue

        assignee = (f.get("assignee") or {}).get("displayName")
        reporter = (f.get("reporter") or {}).get("displayName")
        for person in (assignee, reporter):
            if person:
                people[person] += 1
        rows.append(
            {
                "key": str(issue.get("key", "")),
                "summary": str(f.get("summary") or ""),
                "issue_type": str((f.get("issuetype") or {}).get("name") or ""),
                "status": str((f.get("status") or {}).get("name") or ""),
                "assignee": assignee or "Unassigned",
                "reporter": reporter or "—",
                "story_points": points if isinstance(points, (int, float)) else None,
                "labels": sorted(f.get("labels") or []),
                "reasons": reasons,
                "url": f"{settings.jira_base_url}/browse/{issue.get('key', '')}",
            }
        )

    rows.sort(key=lambda r: (-len(r["reasons"]), r["key"]))
    attendees = [name for name, _ in people.most_common()]

    headers = ["Key", "Summary", "Type", "Status", "Assignee", "Points", "Needs"]
    table_rows = [
        [
            r["key"],
            r["summary"],
            r["issue_type"],
            r["status"],
            r["assignee"],
            r["story_points"],
            ", ".join(r["reasons"]),
        ]
        for r in rows
    ]
    title = f"Refinement readiness — {scope_label}"
    sections = [
        render.paragraph(
            f"{len(rows)} of {len(issues)} item(s) in {scope_label} are not ready. "
            f"Checks applied: {', '.join(checks)}."
        ),
        render.styled_table(
            headers,
            table_rows,
            style=table_style,
            links={0: f"{settings.jira_base_url}/browse/{{value}}"},
        ),
        render.heading(2, "Suggested refinement attendees"),
        render.paragraph(
            "Assignees and reporters of the items above, most-affected first."
        ),
        render.bullet_list(
            [f"{name} ({count} item(s))" for name, count in people.most_common()]
        ),
    ]

    return {
        "scope": scope_label,
        "checks": list(checks),
        "examined": len(issues),
        "not_ready": len(rows),
        "rows": rows,
        "columns": headers,
        "attendees": attendees,
        "markdown": f"### {title}\n\n{render.markdown_table(headers, table_rows)}",
        "confluence": render.page_body(
            title, sections, source="get_refinement_readiness_report"
        ),
        "warnings": _warnings(unmapped, points_field),
    }


def _has_estimate(value: Any) -> bool:
    return isinstance(value, (int, float)) and value > 0


def _has_text(value: Any) -> bool:
    """True if a description field carries content (plain text or ADF)."""
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, dict):  # Atlassian Document Format
        content = value.get("content") or []
        return any(_has_text_node(node) for node in content)
    return False


def _has_text_node(node: Any) -> bool:
    if not isinstance(node, dict):
        return False
    if node.get("type") == "text" and str(node.get("text", "")).strip():
        return True
    return any(_has_text_node(child) for child in node.get("content") or [])
