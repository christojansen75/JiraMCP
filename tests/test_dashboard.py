from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx
import pytest
import respx
from conftest import category_of, dt, history, issue

from jira_confluence_mcp import dashboard
from jira_confluence_mcp.atlassian import AtlassianClient
from jira_confluence_mcp.metrics import build_timeline, burndown

STATUSES = [
    {"name": "To Do", "statusCategory": {"key": "new"}},
    {"name": "In Progress", "statusCategory": {"key": "indeterminate"}},
    {"name": "Done", "statusCategory": {"key": "done"}},
]

DONE_PATH = [
    history("2024-01-02T09:00:00.000+0000", "status", "To Do", "In Progress"),
    history("2024-01-04T09:00:00.000+0000", "status", "In Progress", "Done"),
]

SPRINT = {
    "id": 7,
    "name": "Sprint 7",
    "state": "closed",
    "startDate": "2024-01-01T09:00:00.000+0000",
    "endDate": "2024-01-05T09:00:00.000+0000",
    "completeDate": "2024-01-05T09:00:00.000+0000",
}


def _mock_common(issues):
    respx.get(url__regex=r".*/rest/api/3/status").mock(httpx.Response(200, json=STATUSES))
    respx.get(url__regex=r".*/rest/agile/1\.0/sprint/7$").mock(
        httpx.Response(200, json=SPRINT)
    )
    respx.get(url__regex=r".*/rest/agile/1\.0/sprint/7/issue.*").mock(
        httpx.Response(
            200, json={"startAt": 0, "maxResults": 100, "total": len(issues), "issues": issues}
        )
    )


def _with_changelog(base, histories):
    return dict(base, changelog={"total": len(histories), "histories": histories})


# --------------------------------------------------------------------- burndown


def test_burndown_counts_open_issues_per_day():
    start, end = dt("2024-01-01T09:00:00"), dt("2024-01-05T09:00:00")
    done = build_timeline(start, DONE_PATH, category_of, "Done")
    open_issue = build_timeline(
        start,
        [history("2024-01-02T09:00:00.000+0000", "status", "To Do", "In Progress")],
        category_of,
        "In Progress",
    )
    series = burndown([(done, 5.0), (open_issue, 3.0)], start, end, now=end)

    assert [p["date"] for p in series] == [
        "2024-01-01",
        "2024-01-02",
        "2024-01-03",
        "2024-01-04",
        "2024-01-05",
    ]
    assert [p["remaining_issues"] for p in series] == [2, 2, 2, 1, 1]
    assert [p["remaining_points"] for p in series] == [8.0, 8.0, 8.0, 3.0, 3.0]
    # Ideal line walks total points down to zero across the sprint.
    assert series[0]["ideal_points"] == 8.0
    assert series[-1]["ideal_points"] == 0.0


def test_burndown_shows_scope_added_mid_sprint():
    start, end = dt("2024-01-01T09:00:00"), dt("2024-01-05T09:00:00")
    original = build_timeline(start, [], category_of, "To Do")
    added_later = build_timeline(dt("2024-01-03T09:00:00"), [], category_of, "To Do")
    series = burndown([(original, 2.0), (added_later, 5.0)], start, end, now=end)
    # The added issue does not exist on day 1, then joins on day 3.
    assert [p["remaining_issues"] for p in series] == [1, 1, 2, 2, 2]


def test_burndown_stops_at_today_for_an_active_sprint():
    start = datetime.now(timezone.utc) - timedelta(days=2)
    end = start + timedelta(days=10)
    timeline = build_timeline(start, [], category_of, "To Do")
    series = burndown([(timeline, 1.0)], start, end)
    assert len(series) == 3  # today plus the two elapsed days, not all ten


def test_burndown_is_empty_before_the_sprint_starts():
    start = datetime.now(timezone.utc) + timedelta(days=3)
    end = start + timedelta(days=10)
    timeline = build_timeline(start, [], category_of, "To Do")
    assert burndown([(timeline, 1.0)], start, end) == []


# ---------------------------------------------------------------- sprint health


@respx.mock
async def test_sprint_health_summarises_totals_and_breakdowns(settings):
    _mock_common(
        [
            _with_changelog(issue("SCRUM-1", points=5), DONE_PATH),
            _with_changelog(
                issue("SCRUM-2", status="In Progress", points=3),
                [history("2024-01-02T09:00:00.000+0000", "status", "To Do", "In Progress")],
            ),
            _with_changelog(
                issue("SCRUM-3", status="To Do", points=None, assignee=None), []
            ),
        ]
    )
    async with AtlassianClient(settings) as client:
        report = await dashboard.sprint_health(client, 7)

    totals = report["totals"]
    assert totals["issues"] == 3
    assert totals["completed"] == 1
    assert totals["in_progress"] == 1
    assert totals["to_do"] == 1
    assert totals["carried_over"] == 2
    assert totals["unassigned"] == 1
    assert totals["unestimated"] == 1
    assert totals["points_total"] == 8.0
    assert totals["points_completed"] == 5.0
    assert totals["points_remaining"] == 3.0
    assert report["by_category"] == {
        "to_do": 1,
        "in_progress": 1,
        "done": 1,
        "unknown": 0,
    }
    assert report["burndown"][0]["date"] == "2024-01-01"
    assert {a["assignee"] for a in report["by_assignee"]} == {
        "Ada Lovelace",
        "Unassigned",
    }
    ada = next(a for a in report["by_assignee"] if a["assignee"] == "Ada Lovelace")
    assert ada == {
        "assignee": "Ada Lovelace",
        "total": 2,
        "completed": 1,
        "in_progress": 1,
        "points": 8.0,
    }


@respx.mock
async def test_sprint_health_handles_an_empty_sprint(settings):
    _mock_common([])
    async with AtlassianClient(settings) as client:
        report = await dashboard.sprint_health(client, 7)
    assert report["totals"]["issues"] == 0
    assert report["totals"]["completion_ratio"] is None
    assert report["totals"]["points_ratio"] is None
    assert report["by_assignee"] == []


# ----------------------------------------------------------------- quiet work


def _comments(*entries):
    return {
        "total": len(entries),
        "comments": [
            {"created": created, "author": {"displayName": author}}
            for created, author in entries
        ],
    }


@respx.mock
async def test_stale_report_flags_issues_with_no_recent_comment(settings):
    recent = (datetime.now(timezone.utc) - timedelta(hours=3)).strftime(
        "%Y-%m-%dT%H:%M:%S.000+0000"
    )
    old = (datetime.now(timezone.utc) - timedelta(days=4)).strftime(
        "%Y-%m-%dT%H:%M:%S.000+0000"
    )
    _mock_common(
        [
            _with_changelog(issue("SCRUM-1", status="In Progress"), []),
            _with_changelog(
                issue("SCRUM-2", status="In Progress", assignee="Grace Hopper"), []
            ),
            _with_changelog(issue("SCRUM-3", status="Done"), DONE_PATH),
        ]
    )
    respx.get(url__regex=r".*/issue/SCRUM-1/comment.*").mock(
        httpx.Response(200, json=_comments((old, "Ada Lovelace")))
    )
    respx.get(url__regex=r".*/issue/SCRUM-2/comment.*").mock(
        httpx.Response(200, json=_comments((recent, "Grace Hopper")))
    )

    async with AtlassianClient(settings) as client:
        report = await dashboard.stale_issues_report(client, sprint_id=7, quiet_days=1.0)

    # Done work is never chased; the recently-commented issue is not flagged.
    assert report["examined"] == 2
    assert [r["key"] for r in report["rows"]] == ["SCRUM-1"]
    row = report["rows"][0]
    assert row["last_comment_author"] == "Ada Lovelace"
    assert row["days_since_comment"] >= 3.9
    assert report["by_assignee"] == [{"assignee": "Ada Lovelace", "quiet_issues": 1}]


@respx.mock
async def test_stale_report_flags_issues_that_were_never_commented(settings):
    _mock_common([_with_changelog(issue("SCRUM-1", status="In Progress"), [])])
    respx.get(url__regex=r".*/issue/SCRUM-1/comment.*").mock(
        httpx.Response(200, json={"total": 0, "comments": []})
    )
    async with AtlassianClient(settings) as client:
        report = await dashboard.stale_issues_report(client, sprint_id=7, quiet_days=1.0)
    row = report["rows"][0]
    assert row["comment_count"] == 0
    assert row["days_since_comment"] is None
    assert row["last_comment_author"] is None
    assert row["days_quiet"] > 1


@respx.mock
async def test_stale_report_can_include_work_not_yet_started(settings):
    recent = (datetime.now(timezone.utc) - timedelta(days=5)).strftime(
        "%Y-%m-%dT%H:%M:%S.000+0000"
    )
    _mock_common([_with_changelog(issue("SCRUM-9", status="To Do"), [])])
    respx.get(url__regex=r".*/issue/SCRUM-9/comment.*").mock(
        httpx.Response(200, json=_comments((recent, "Ada Lovelace")))
    )
    async with AtlassianClient(settings) as client:
        only_active = await dashboard.stale_issues_report(client, sprint_id=7)
        everything = await dashboard.stale_issues_report(
            client, sprint_id=7, only_in_progress=False
        )
    assert only_active["examined"] == 0
    assert everything["quiet"] == 1


@respx.mock
async def test_stale_report_needs_a_scope(settings):
    respx.get(url__regex=r".*/rest/api/3/status").mock(httpx.Response(200, json=STATUSES))
    async with AtlassianClient(settings) as client:
        with pytest.raises(ValueError, match="sprint_id or project_key"):
            await dashboard.stale_issues_report(client)
