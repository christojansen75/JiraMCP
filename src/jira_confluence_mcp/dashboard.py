"""Dashboard-facing report builders.

These are additions for the front end rather than the original four MCP
tools, so they live apart from :mod:`reports`: a single-call sprint
overview (cards + burndown) and a "who has gone quiet" detector built on
comment recency.

They reuse the fetching/normalising helpers from :mod:`reports` rather
than duplicating them.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from datetime import datetime, timezone
from typing import Any

from .atlassian import AtlassianClient
from .metrics import (
    DONE,
    IN_PROGRESS,
    TODO,
    UNKNOWN,
    IssueMetrics,
    StatusInterval,
    build_timeline,
    burndown,
    issue_metrics,
    parse_dt,
    sprint_window,
)
from .reports import (
    _CHANGELOG_CONCURRENCY,
    _ISSUE_FIELDS,
    _category_resolver,
    _hydrate_changelogs,
    _warnings,
    sprint_summary,
)
from . import render


async def sprint_health(
    client: AtlassianClient,
    sprint_id: int,
    *,
    table_style: str = "plain",
) -> dict[str, Any]:
    """Everything the overview screen needs about one sprint, in one call."""
    sprint = await client.get_sprint(sprint_id)
    points_field = await client.story_points_field()
    category_of, unmapped = await _category_resolver(client)
    fields = list(_ISSUE_FIELDS) + ([points_field] if points_field else [])

    issues = await client.get_sprint_issues(sprint_id, fields=fields, expand="changelog")
    histories = await _hydrate_changelogs(client, issues)
    as_of = sprint_window(sprint)
    now = datetime.now(timezone.utc)

    metrics: list[IssueMetrics] = []
    timelines: list[tuple[list[StatusInterval], float | None]] = []
    for issue in issues:
        issue_histories = histories.get(str(issue.get("key", "")), [])
        computed = issue_metrics(
            issue,
            as_of=as_of,
            category_of=category_of,
            story_points_field=points_field,
            browse_base=client.settings.jira_base_url,
            histories=issue_histories,
        )
        metrics.append(computed)
        issue_fields = issue.get("fields") or {}
        created = parse_dt(issue_fields.get("created")) or as_of
        status_name = str((issue_fields.get("status") or {}).get("name") or "")
        timelines.append(
            (
                build_timeline(created, issue_histories, category_of, status_name),
                computed.story_points,
            )
        )

    by_category = Counter(m.status_category for m in metrics)
    by_status = Counter(m.status for m in metrics)
    points_total = sum(m.story_points or 0.0 for m in metrics)
    points_done = sum(m.story_points or 0.0 for m in metrics if m.completed)
    completed = [m for m in metrics if m.completed]

    start = parse_dt(sprint.get("startDate"))
    end = parse_dt(sprint.get("endDate"))
    series = burndown(timelines, start, end, now=now) if start and end else []

    per_assignee: dict[str, dict[str, Any]] = {}
    for m in metrics:
        bucket = per_assignee.setdefault(
            m.assignee,
            {
                "assignee": m.assignee,
                "total": 0,
                "completed": 0,
                "in_progress": 0,
                "points": 0.0,
            },
        )
        bucket["total"] += 1
        bucket["points"] += m.story_points or 0.0
        if m.completed:
            bucket["completed"] += 1
        elif m.status_category == IN_PROGRESS:
            bucket["in_progress"] += 1

    elapsed_ratio = None
    if start and end and end > start:
        span = (end - start).total_seconds()
        elapsed_ratio = min(1.0, max(0.0, (min(now, end) - start).total_seconds() / span))

    days_remaining = None
    if end:
        days_remaining = round(max(0.0, (end - now).total_seconds() / 86400), 1)

    name = str(sprint.get("name") or f"Sprint {sprint_id}")
    headers = ["Status", "Issues", "Points"]
    table_rows = [
        [
            status,
            count,
            round(sum(m.story_points or 0.0 for m in metrics if m.status == status), 1),
        ]
        for status, count in by_status.most_common()
    ]

    return {
        "sprint": sprint_summary(sprint),
        "generated_at": now.isoformat(),
        "totals": {
            "issues": len(metrics),
            "completed": len(completed),
            "in_progress": by_category.get(IN_PROGRESS, 0),
            "to_do": by_category.get(TODO, 0),
            "carried_over": sum(1 for m in metrics if m.carried_over),
            "unassigned": sum(1 for m in metrics if m.assignee == "Unassigned"),
            "unestimated": sum(1 for m in metrics if not m.story_points),
            "points_total": round(points_total, 1),
            "points_completed": round(points_done, 1),
            "points_remaining": round(points_total - points_done, 1),
            "completion_ratio": round(len(completed) / len(metrics), 3) if metrics else None,
            "points_ratio": round(points_done / points_total, 3) if points_total else None,
            "elapsed_ratio": round(elapsed_ratio, 3) if elapsed_ratio is not None else None,
            "days_remaining": days_remaining,
        },
        "by_status": [{"status": s, "count": c} for s, c in by_status.most_common()],
        "by_category": {
            "to_do": by_category.get(TODO, 0),
            "in_progress": by_category.get(IN_PROGRESS, 0),
            "done": by_category.get(DONE, 0),
            "unknown": by_category.get(UNKNOWN, 0),
        },
        "by_assignee": sorted(
            (dict(v, points=round(v["points"], 1)) for v in per_assignee.values()),
            key=lambda a: (-a["total"], a["assignee"]),
        ),
        "burndown": series,
        "issues": [m.as_dict() for m in metrics],
        "columns": headers,
        "markdown": f"### Sprint health — {name}\n\n{render.markdown_table(headers, table_rows)}",
        "confluence": render.page_body(
            f"Sprint health — {name}",
            [
                render.paragraph(
                    f"{len(completed)} of {len(metrics)} issue(s) complete; "
                    f"{round(points_done, 1)} of {round(points_total, 1)} point(s)."
                ),
                render.styled_table(headers, table_rows, style=table_style),
            ],
            source="get_sprint_health",
        ),
        "warnings": _warnings(unmapped, points_field),
    }


async def stale_issues_report(
    client: AtlassianClient,
    *,
    sprint_id: int | None = None,
    project_key: str | None = None,
    quiet_days: float = 1.0,
    only_in_progress: bool = True,
    limit: int = 100,
    table_style: str = "plain",
) -> dict[str, Any]:
    """Work that has gone quiet — no recent comment and no recent transition.

    The team logs daily progress as comments on the story, so comment
    recency is the primary signal and the changelog is the fallback for
    issues that have never been commented on.
    """
    points_field = await client.story_points_field()
    category_of, unmapped = await _category_resolver(client)
    fields = list(_ISSUE_FIELDS) + ["updated"] + ([points_field] if points_field else [])

    if sprint_id is not None:
        sprint = await client.get_sprint(sprint_id)
        issues = await client.get_sprint_issues(
            sprint_id, fields=fields, expand="changelog"
        )
        scope_label = f"sprint {sprint.get('name') or sprint_id}"
    elif project_key:
        jql = (
            f"project = {project_key} AND statusCategory = 4 "
            "ORDER BY updated ASC"
        )
        issues = await client.search_issues(
            jql, fields=fields, expand="changelog", limit=limit
        )
        scope_label = f"project {project_key} (in progress)"
    else:
        raise ValueError("stale_issues_report needs sprint_id or project_key")

    candidates = []
    for issue in issues:
        status_name = str(((issue.get("fields") or {}).get("status") or {}).get("name") or "")
        category = category_of(status_name)
        if category == DONE:
            continue
        if only_in_progress and category != IN_PROGRESS:
            continue
        candidates.append(issue)
    candidates = candidates[:limit]

    semaphore = asyncio.Semaphore(_CHANGELOG_CONCURRENCY)

    async def newest_comment(key: str) -> tuple[datetime | None, str | None, int]:
        async with semaphore:
            comments = await client.get_comments(key)
        if not comments:
            return None, None, 0
        newest = max(comments, key=lambda c: str(c.get("created") or ""))
        author = (newest.get("author") or {}).get("displayName")
        return parse_dt(newest.get("created")), author, len(comments)

    comment_data = await asyncio.gather(
        *(newest_comment(str(i.get("key", ""))) for i in candidates)
    )

    now = datetime.now(timezone.utc)
    rows: list[dict[str, Any]] = []
    for issue, (commented_at, author, comment_count) in zip(candidates, comment_data):
        issue_fields = issue.get("fields") or {}
        changelog = (issue.get("changelog") or {}).get("histories") or []
        change_times = [parse_dt(h.get("created")) for h in changelog]
        last_change = max((t for t in change_times if t), default=None)
        created = parse_dt(issue_fields.get("created"))
        last_activity = max(
            (t for t in (commented_at, last_change, created) if t), default=now
        )
        days_quiet = round((now - last_activity).total_seconds() / 86400, 2)
        days_since_comment = (
            round((now - commented_at).total_seconds() / 86400, 2) if commented_at else None
        )
        # Never commented => fall back to any activity at all.
        measure = days_since_comment if days_since_comment is not None else days_quiet
        if measure < quiet_days:
            continue

        points = issue_fields.get(points_field) if points_field else None
        rows.append(
            {
                "key": str(issue.get("key", "")),
                "summary": str(issue_fields.get("summary") or ""),
                "status": str((issue_fields.get("status") or {}).get("name") or ""),
                "assignee": (issue_fields.get("assignee") or {}).get("displayName")
                or "Unassigned",
                "story_points": points if isinstance(points, (int, float)) else None,
                "days_quiet": days_quiet,
                "days_since_comment": days_since_comment,
                "comment_count": comment_count,
                "last_comment_at": commented_at.isoformat() if commented_at else None,
                "last_comment_author": author,
                "last_change_at": last_change.isoformat() if last_change else None,
                "url": f"{client.settings.jira_base_url}/browse/{issue.get('key', '')}",
            }
        )

    rows.sort(
        key=lambda r: -(r["days_since_comment"] if r["days_since_comment"] is not None else r["days_quiet"])
    )
    per_dev = Counter(r["assignee"] for r in rows)

    headers = ["Key", "Summary", "Assignee", "Status", "Days quiet", "Last comment by"]
    table_rows = [
        [
            r["key"],
            r["summary"],
            r["assignee"],
            r["status"],
            r["days_since_comment"] if r["days_since_comment"] is not None else r["days_quiet"],
            r["last_comment_author"] or "never commented",
        ]
        for r in rows
    ]
    title = f"Quiet work — {scope_label}"

    return {
        "scope": scope_label,
        "quiet_days": quiet_days,
        "examined": len(candidates),
        "quiet": len(rows),
        "rows": rows,
        "columns": headers,
        "by_assignee": [
            {"assignee": name, "quiet_issues": count}
            for name, count in per_dev.most_common()
        ],
        "markdown": f"### {title}\n\n{render.markdown_table(headers, table_rows)}",
        "confluence": render.page_body(
            title,
            [
                render.paragraph(
                    f"{len(rows)} of {len(candidates)} active item(s) have had no "
                    f"update for more than {quiet_days} day(s)."
                ),
                render.styled_table(
                    headers,
                    table_rows,
                    style=table_style,
                    links={0: f"{client.settings.jira_base_url}/browse/{{value}}"},
                ),
            ],
            source="get_stale_issues",
        ),
        "warnings": _warnings(unmapped, points_field),
    }
