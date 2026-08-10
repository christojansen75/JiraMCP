from __future__ import annotations

import httpx
import pytest
import respx
from conftest import history, issue

from jira_confluence_mcp.atlassian import AtlassianClient
from jira_confluence_mcp import reports

STATUSES = [
    {"name": "To Do", "statusCategory": {"key": "new"}},
    {"name": "Needs Refinement", "statusCategory": {"key": "new"}},
    {"name": "In Progress", "statusCategory": {"key": "indeterminate"}},
    {"name": "Done", "statusCategory": {"key": "done"}},
]

DONE_PATH = [
    history("2024-01-02T09:00:00.000+0000", "status", "To Do", "In Progress"),
    history("2024-01-04T09:00:00.000+0000", "status", "In Progress", "Done"),
]

SPRINT_7 = {
    "id": 7,
    "name": "Sprint 7",
    "state": "closed",
    "startDate": "2024-01-01T09:00:00.000+0000",
    "endDate": "2024-01-05T09:00:00.000+0000",
    "completeDate": "2024-01-05T09:00:00.000+0000",
    "originBoardId": 1,
}


def _mock_statuses():
    respx.get(url__regex=r".*/rest/api/3/status").mock(
        httpx.Response(200, json=STATUSES)
    )


def _mock_sprint(sprint):
    respx.get(url__regex=rf".*/rest/agile/1\.0/sprint/{sprint['id']}$").mock(
        httpx.Response(200, json=sprint)
    )


def _mock_sprint_issues(sprint_id, issues):
    respx.get(url__regex=rf".*/rest/agile/1\.0/sprint/{sprint_id}/issue.*").mock(
        httpx.Response(
            200,
            json={"startAt": 0, "maxResults": 100, "total": len(issues), "issues": issues},
        )
    )


def _with_changelog(base, histories, total=None):
    payload = dict(base)
    payload["changelog"] = {
        "startAt": 0,
        "maxResults": 100,
        "total": total if total is not None else len(histories),
        "histories": histories,
    }
    return payload


@respx.mock
async def test_sprint_issues_report_filters_by_status_and_renders(settings):
    _mock_statuses()
    _mock_sprint(SPRINT_7)
    _mock_sprint_issues(
        7,
        [
            issue("SCRUM-1", status="Needs Refinement", points=None, summary="Login flow"),
            issue("SCRUM-2", status="Needs Refinement", points=3, assignee="Grace Hopper"),
        ],
    )
    async with AtlassianClient(settings) as client:
        report = await reports.sprint_issues_report(
            client, 7, statuses=["Needs Refinement"], project_key="SCRUM"
        )

    assert report["count"] == 2
    assert [r["key"] for r in report["rows"]] == ["SCRUM-1", "SCRUM-2"]
    assert report["rows"][0]["story_points"] is None
    assert "Login flow" in report["markdown"]
    assert "<h1>Sprint issues — Sprint 7</h1>" in report["confluence"]
    assert "/browse/SCRUM-1" in report["confluence"]

    # The status filter must reach Jira as JQL, not be applied client-side.
    issue_call = next(
        c for c in respx.calls if "/sprint/7/issue" in str(c.request.url)
    )
    jql = issue_call.request.url.params["jql"]
    assert 'project = SCRUM' in jql
    assert 'status in ("Needs Refinement")' in jql


@respx.mock
async def test_developer_history_uses_changelog_for_completion_and_carryover(settings):
    _mock_statuses()
    _mock_sprint(SPRINT_7)
    _mock_sprint_issues(
        7,
        [
            _with_changelog(issue("SCRUM-1", points=5), DONE_PATH),
            _with_changelog(
                issue("SCRUM-2", status="In Progress", points=3),
                [history("2024-01-02T09:00:00.000+0000", "status", "To Do", "In Progress")],
            ),
            _with_changelog(
                issue("SCRUM-3", assignee="Grace Hopper", points=2), DONE_PATH
            ),
        ],
    )
    async with AtlassianClient(settings) as client:
        report = await reports.developer_sprint_history(client, [7])

    rows = {r["developer"]: r for r in report["rows"]}
    assert rows["Ada Lovelace"]["tickets_completed"] == 1
    assert rows["Ada Lovelace"]["tickets_carried_over"] == 1
    assert rows["Ada Lovelace"]["points_completed"] == 5
    assert rows["Ada Lovelace"]["avg_cycle_time_hours"] == 48.0
    assert rows["Grace Hopper"]["tickets_completed"] == 1
    assert report["warnings"] == []
    assert "Developer" in report["columns"][0]
    # Developer is a column in one flat table, not a table per developer.
    assert report["confluence"].count("<table>") == 1


@respx.mock
async def test_developer_history_tops_up_truncated_changelogs(settings):
    _mock_statuses()
    _mock_sprint(SPRINT_7)
    _mock_sprint_issues(
        7,
        [_with_changelog(issue("SCRUM-1"), DONE_PATH[:1], total=2)],
    )
    full = respx.get(url__regex=r".*/rest/api/3/issue/SCRUM-1/changelog.*").mock(
        httpx.Response(200, json={"values": DONE_PATH, "total": 2, "isLast": True})
    )
    async with AtlassianClient(settings) as client:
        report = await reports.developer_sprint_history(client, [7])

    assert full.call_count == 1
    assert report["rows"][0]["tickets_completed"] == 1


@respx.mock
async def test_developer_history_warns_about_unmapped_statuses(settings):
    respx.get(url__regex=r".*/rest/api/3/status").mock(httpx.Response(200, json=[]))
    _mock_sprint(SPRINT_7)
    _mock_sprint_issues(7, [_with_changelog(issue("SCRUM-1"), DONE_PATH)])
    async with AtlassianClient(settings) as client:
        report = await reports.developer_sprint_history(client, [7])
    assert any("unknown" in w for w in report["warnings"])


@respx.mock
async def test_table_filter_style_is_applied_to_the_published_body(settings):
    _mock_statuses()
    _mock_sprint(SPRINT_7)
    _mock_sprint_issues(7, [_with_changelog(issue("SCRUM-1"), DONE_PATH)])
    async with AtlassianClient(settings) as client:
        report = await reports.developer_sprint_history(
            client, [7], table_style="table-filter"
        )
    assert 'ac:name="table-filter"' in report["confluence"]


@respx.mock
async def test_refinement_report_flags_missing_estimate_and_labels(settings):
    _mock_statuses()
    respx.get(url__regex=r".*/rest/agile/1\.0/board/1/backlog.*").mock(
        httpx.Response(
            200,
            json={
                "startAt": 0,
                "maxResults": 100,
                "total": 3,
                "issues": [
                    issue("SCRUM-10", status="To Do", points=None, labels=[]),
                    issue(
                        "SCRUM-11",
                        status="To Do",
                        points=5,
                        labels=["DOR", "DOD"],
                        assignee="Grace Hopper",
                    ),
                    issue(
                        "SCRUM-12",
                        status="To Do",
                        points=3,
                        labels=["dor"],
                        assignee="Grace Hopper",
                    ),
                ],
            },
        )
    )
    async with AtlassianClient(settings) as client:
        report = await reports.refinement_readiness_report(client, board_id=1)

    assert report["examined"] == 3
    assert report["not_ready"] == 2
    flagged = {r["key"]: r["reasons"] for r in report["rows"]}
    assert flagged["SCRUM-10"] == ["no estimate", "missing DOR label"] + [
        "missing DOD label"
    ]
    assert flagged["SCRUM-12"] == ["missing DOD label"]  # lower-case label matches
    assert "SCRUM-11" not in flagged
    # Attendees: assignees + reporters of flagged items, most affected first.
    assert report["attendees"][0] == "Grace Hopper"
    assert "Ada Lovelace" in report["attendees"]


@respx.mock
async def test_refinement_description_check_is_opt_in(settings):
    _mock_statuses()
    respx.get(url__regex=r".*/rest/agile/1\.0/board/1/backlog.*").mock(
        httpx.Response(
            200,
            json={
                "startAt": 0,
                "maxResults": 100,
                "total": 1,
                "issues": [
                    issue(
                        "SCRUM-20",
                        points=5,
                        labels=["DOR", "DOD"],
                        description={"type": "doc", "content": []},
                    )
                ],
            },
        )
    )
    async with AtlassianClient(settings) as client:
        without = await reports.refinement_readiness_report(client, board_id=1)
        with_check = await reports.refinement_readiness_report(
            client, board_id=1, checks=("estimate", "dor", "dod", "description")
        )
    assert without["not_ready"] == 0
    assert with_check["rows"][0]["reasons"] == ["empty description"]


@respx.mock
async def test_refinement_report_rejects_unknown_checks(settings):
    _mock_statuses()
    async with AtlassianClient(settings) as client:
        with pytest.raises(ValueError, match="unknown check"):
            await reports.refinement_readiness_report(
                client, board_id=1, checks=("estimate", "velocity")
            )


@respx.mock
async def test_refinement_backlog_without_board_uses_jql(settings):
    _mock_statuses()
    search = respx.get(url__regex=r".*/rest/api/3/search/jql.*").mock(
        httpx.Response(200, json={"issues": [issue("SCRUM-30", points=None)], "isLast": True})
    )
    async with AtlassianClient(settings) as client:
        report = await reports.refinement_readiness_report(
            client, board_id=None, project_key="SCRUM"
        )
    assert report["not_ready"] == 1
    jql = search.calls.last.request.url.params["jql"]
    assert "project = SCRUM" in jql and "statusCategory != Done" in jql


@respx.mock
async def test_refinement_needs_a_scope(settings):
    _mock_statuses()
    async with AtlassianClient(settings) as client:
        with pytest.raises(ValueError, match="board_id or project_key"):
            await reports.refinement_readiness_report(
                client, board_id=None, project_key=None
            )
        with pytest.raises(ValueError, match="requires sprint_id"):
            await reports.refinement_readiness_report(client, scope="sprint")
