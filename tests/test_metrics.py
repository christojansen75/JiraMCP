from __future__ import annotations

from datetime import datetime, timedelta, timezone

from conftest import category_of, dt, history, issue

from jira_confluence_mcp.metrics import (
    build_timeline,
    completed_at,
    first_entry_into,
    issue_metrics,
    parse_dt,
    rollup_by_developer,
    seconds_in_category,
    sprint_window,
    status_at,
)

CREATED = "2024-01-01T09:00:00.000+0000"
AS_OF = dt("2024-01-05T09:00:00")

STRAIGHT_THROUGH = [
    history("2024-01-02T09:00:00.000+0000", "status", "To Do", "In Progress"),
    history("2024-01-04T09:00:00.000+0000", "status", "In Progress", "Done"),
]


def test_parse_dt_handles_jira_offset_without_colon():
    assert parse_dt("2024-01-15T10:30:00.000+0200") == datetime(
        2024, 1, 15, 8, 30, tzinfo=timezone.utc
    )
    assert parse_dt("2024-01-15T10:30:00.000Z") == datetime(
        2024, 1, 15, 10, 30, tzinfo=timezone.utc
    )
    assert parse_dt(None) is None
    assert parse_dt("not a date") is None


def test_timeline_without_transitions_is_one_open_interval():
    timeline = build_timeline(dt("2024-01-01T09:00:00"), [], category_of, "To Do")
    assert len(timeline) == 1
    assert timeline[0].status == "To Do"
    assert timeline[0].category == "new"
    assert timeline[0].end is None


def test_timeline_starts_at_creation_in_the_first_from_status():
    timeline = build_timeline(dt("2024-01-01T09:00:00"), STRAIGHT_THROUGH, category_of, "Done")
    assert [i.status for i in timeline] == ["To Do", "In Progress", "Done"]
    assert timeline[0].start == dt("2024-01-01T09:00:00")
    assert timeline[0].end == dt("2024-01-02T09:00:00")
    assert timeline[-1].end is None


def test_timeline_ignores_non_status_changes_and_sorts_by_time():
    histories = [
        history("2024-01-04T09:00:00.000+0000", "status", "In Progress", "Done"),
        history("2024-01-03T09:00:00.000+0000", "assignee", "Ada", "Grace"),
        history("2024-01-02T09:00:00.000+0000", "status", "To Do", "In Progress"),
    ]
    timeline = build_timeline(dt("2024-01-01T09:00:00"), histories, category_of, "Done")
    assert [i.status for i in timeline] == ["To Do", "In Progress", "Done"]


def test_status_at_and_time_in_category():
    timeline = build_timeline(dt("2024-01-01T09:00:00"), STRAIGHT_THROUGH, category_of, "Done")
    assert status_at(timeline, dt("2024-01-03T09:00:00")).status == "In Progress"
    assert seconds_in_category(timeline, "indeterminate", AS_OF) == 48 * 3600
    assert first_entry_into(timeline, "indeterminate") == dt("2024-01-02T09:00:00")


def test_completed_at_returns_the_moment_work_reached_done():
    timeline = build_timeline(dt("2024-01-01T09:00:00"), STRAIGHT_THROUGH, category_of, "Done")
    assert completed_at(timeline, AS_OF) == dt("2024-01-04T09:00:00")


def test_reopened_issue_is_not_completed():
    histories = STRAIGHT_THROUGH + [
        history("2024-01-04T15:00:00.000+0000", "status", "Done", "In Progress")
    ]
    timeline = build_timeline(dt("2024-01-01T09:00:00"), histories, category_of, "In Progress")
    assert completed_at(timeline, AS_OF) is None


def test_reopened_then_closed_again_reports_the_final_close():
    histories = STRAIGHT_THROUGH + [
        history("2024-01-04T15:00:00.000+0000", "status", "Done", "In Progress"),
        history("2024-01-04T18:00:00.000+0000", "status", "In Progress", "Done"),
    ]
    timeline = build_timeline(dt("2024-01-01T09:00:00"), histories, category_of, "Done")
    assert completed_at(timeline, AS_OF) == dt("2024-01-04T18:00:00")


def test_completion_is_judged_at_sprint_close_not_now():
    """Closed after the sprint ended => carried over for that sprint."""
    timeline = build_timeline(dt("2024-01-01T09:00:00"), STRAIGHT_THROUGH, category_of, "Done")
    assert completed_at(timeline, dt("2024-01-03T09:00:00")) is None


def test_contiguous_done_statuses_collapse_to_the_first_entry():
    histories = STRAIGHT_THROUGH + [
        history("2024-01-04T12:00:00.000+0000", "status", "Done", "Closed")
    ]
    timeline = build_timeline(dt("2024-01-01T09:00:00"), histories, category_of, "Closed")
    assert completed_at(timeline, AS_OF) == dt("2024-01-04T09:00:00")


def test_issue_metrics_end_to_end():
    metrics = issue_metrics(
        issue("SCRUM-1", created=CREATED),
        as_of=AS_OF,
        category_of=category_of,
        story_points_field="customfield_10016",
        browse_base="https://example.atlassian.net",
        histories=STRAIGHT_THROUGH,
    )
    assert metrics.completed is True
    assert metrics.carried_over is False
    assert metrics.cycle_time_hours == 48.0
    assert metrics.lead_time_hours == 72.0
    assert metrics.in_progress_hours == 48.0
    assert metrics.story_points == 5
    assert metrics.url == "https://example.atlassian.net/browse/SCRUM-1"


def test_issue_metrics_for_unfinished_work_caps_in_progress_at_sprint_close():
    histories = [history("2024-01-02T09:00:00.000+0000", "status", "To Do", "In Progress")]
    metrics = issue_metrics(
        issue("SCRUM-2", status="In Progress", points=3, created=CREATED),
        as_of=AS_OF,
        category_of=category_of,
        story_points_field="customfield_10016",
        browse_base="https://example.atlassian.net",
        histories=histories,
    )
    assert metrics.completed is False
    assert metrics.carried_over is True
    assert metrics.cycle_time_hours is None
    assert metrics.lead_time_hours is None
    assert metrics.in_progress_hours == 72.0  # Jan 2 09:00 -> Jan 5 09:00


def test_unassigned_is_labelled_not_dropped():
    metrics = issue_metrics(
        issue("SCRUM-3", assignee=None),
        as_of=AS_OF,
        category_of=category_of,
        story_points_field="customfield_10016",
        browse_base="https://example.atlassian.net",
        histories=[],
    )
    assert metrics.assignee == "Unassigned"


def test_sprint_window_prefers_complete_then_end_then_now():
    assert sprint_window(
        {"completeDate": "2024-01-05T09:00:00.000+0000", "endDate": "2024-01-06T09:00:00.000+0000"}
    ) == dt("2024-01-05T09:00:00")
    assert sprint_window({"endDate": "2024-01-06T09:00:00.000+0000"}) == dt(
        "2024-01-06T09:00:00"
    )
    now = datetime.now(timezone.utc)
    assert (sprint_window({}, now=now) - now).total_seconds() == 0


def test_sprint_window_never_runs_past_now_for_an_active_sprint():
    """An active sprint ends in the future; metrics must stop at today."""
    now = datetime.now(timezone.utc)
    future_end = (now + timedelta(days=8)).strftime("%Y-%m-%dT%H:%M:%S.000+0000")
    assert sprint_window({"endDate": future_end}, now=now) == now


def test_in_progress_time_for_an_active_sprint_stops_at_today():
    now = datetime.now(timezone.utc)
    started = now - timedelta(days=3)
    sprint = {
        "startDate": (now - timedelta(days=6)).strftime("%Y-%m-%dT%H:%M:%S.000+0000"),
        "endDate": (now + timedelta(days=8)).strftime("%Y-%m-%dT%H:%M:%S.000+0000"),
    }
    metrics = issue_metrics(
        issue(
            "SCRUM-1",
            status="In Progress",
            created=(now - timedelta(days=6)).strftime("%Y-%m-%dT%H:%M:%S.000+0000"),
        ),
        as_of=sprint_window(sprint, now=now),
        category_of=category_of,
        story_points_field="customfield_10016",
        browse_base="https://x",
        histories=[
            history(
                started.strftime("%Y-%m-%dT%H:%M:%S.000+0000"),
                "status",
                "To Do",
                "In Progress",
            )
        ],
    )
    # ~72 hours, not the 264 you would get by measuring to the sprint end.
    assert 71 <= (metrics.in_progress_hours or 0) <= 73


def test_rollup_groups_by_developer_and_sprint():
    done = issue_metrics(
        issue("SCRUM-1"),
        as_of=AS_OF,
        category_of=category_of,
        story_points_field="customfield_10016",
        browse_base="https://x",
        histories=STRAIGHT_THROUGH,
    )
    carried = issue_metrics(
        issue("SCRUM-2", status="In Progress", points=3),
        as_of=AS_OF,
        category_of=category_of,
        story_points_field="customfield_10016",
        browse_base="https://x",
        histories=[history("2024-01-02T09:00:00.000+0000", "status", "To Do", "In Progress")],
    )
    other = issue_metrics(
        issue("SCRUM-3", assignee="Grace Hopper", points=2),
        as_of=AS_OF,
        category_of=category_of,
        story_points_field="customfield_10016",
        browse_base="https://x",
        histories=STRAIGHT_THROUGH,
    )
    unassigned = issue_metrics(
        issue("SCRUM-4", assignee=None),
        as_of=AS_OF,
        category_of=category_of,
        story_points_field="customfield_10016",
        browse_base="https://x",
        histories=STRAIGHT_THROUGH,
    )
    sprint = {"id": 7, "name": "Sprint 7"}

    rows = rollup_by_developer([(sprint, [done, carried, other, unassigned])])
    assert [r.developer for r in rows] == ["Ada Lovelace", "Grace Hopper"]

    ada = rows[0]
    assert ada.tickets_total == 2
    assert ada.tickets_completed == 1
    assert ada.tickets_carried_over == 1
    assert ada.points_completed == 5
    assert ada.avg_cycle_time_hours == 48.0
    assert ada.avg_in_progress_hours == 60.0  # (48 + 72) / 2
    assert ada.sprint_name == "Sprint 7"

    with_unassigned = rollup_by_developer(
        [(sprint, [done, unassigned])], include_unassigned=True
    )
    assert "Unassigned" in [r.developer for r in with_unassigned]
