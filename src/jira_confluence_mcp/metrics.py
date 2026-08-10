"""Changelog-derived sprint metrics.

Pure functions over already-fetched Jira payloads, so the interesting
logic (time-in-status, carry-over, cycle/lead time) is unit-testable
without an instance.

Jira status *categories* rather than status names are used throughout, so
a team renaming "In Progress" to "Development" does not silently break
the numbers. The three category keys are Jira's own: ``new``,
``indeterminate`` (in progress) and ``done``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from statistics import mean
from typing import Any, Callable, Iterable, Sequence

TODO = "new"
IN_PROGRESS = "indeterminate"
DONE = "done"
UNKNOWN = "unknown"

_OFFSET_NO_COLON = re.compile(r"([+-]\d{2})(\d{2})$")


def parse_dt(value: Any) -> datetime | None:
    """Parse Jira timestamps (``2024-01-15T10:30:00.000+0200``) to aware UTC."""
    if not value or not isinstance(value, str):
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    text = _OFFSET_NO_COLON.sub(r"\1:\2", text)
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _hours(seconds: float) -> float:
    return round(seconds / 3600.0, 2)


@dataclass(frozen=True)
class StatusInterval:
    status: str
    category: str
    start: datetime
    end: datetime | None  # None => still in this status

    def overlap_seconds(self, until: datetime) -> float:
        end = self.end or until
        end = min(end, until)
        return max(0.0, (end - self.start).total_seconds())


def build_timeline(
    created: datetime,
    histories: Sequence[dict[str, Any]],
    category_of: Callable[[str], str],
    current_status: str | None = None,
) -> list[StatusInterval]:
    """Reconstruct the status history of an issue as contiguous intervals.

    ``histories`` is the raw ``changelog.histories`` list. Entries without a
    status transition are ignored. The first interval starts at issue
    creation in whatever status the first transition moved *away* from.
    """
    transitions: list[tuple[datetime, str, str]] = []
    for history in histories or []:
        when = parse_dt(history.get("created"))
        if when is None:
            continue
        for item in history.get("items") or []:
            if str(item.get("field", "")).lower() != "status":
                continue
            transitions.append(
                (
                    when,
                    str(item.get("fromString") or ""),
                    str(item.get("toString") or ""),
                )
            )
    transitions.sort(key=lambda t: t[0])

    if not transitions:
        status = current_status or ""
        return [StatusInterval(status, category_of(status), created, None)]

    intervals: list[StatusInterval] = []
    first_status = transitions[0][1] or (current_status or "")
    intervals.append(
        StatusInterval(first_status, category_of(first_status), created, transitions[0][0])
    )
    for index, (when, _from, to) in enumerate(transitions):
        end = transitions[index + 1][0] if index + 1 < len(transitions) else None
        intervals.append(StatusInterval(to, category_of(to), when, end))
    # Drop zero-length intervals from same-second transitions.
    return [i for i in intervals if i.end is None or i.end > i.start]


def status_at(timeline: Sequence[StatusInterval], moment: datetime) -> StatusInterval | None:
    for interval in timeline:
        if interval.start <= moment and (interval.end is None or moment < interval.end):
            return interval
    if timeline and moment >= timeline[-1].start:
        return timeline[-1]
    return None


def completed_at(
    timeline: Sequence[StatusInterval], as_of: datetime
) -> datetime | None:
    """When the issue reached (and stayed in) a done status, as of ``as_of``.

    Re-opened work is handled: if the issue was done and then moved back out
    before ``as_of``, it does not count as completed. If it was closed,
    re-opened and closed again, the *final* close is returned.
    """
    current = status_at(timeline, as_of)
    if current is None or current.category != DONE:
        return None
    index = timeline.index(current)
    while index > 0 and timeline[index - 1].category == DONE:
        index -= 1
    return timeline[index].start


def first_entry_into(
    timeline: Sequence[StatusInterval], category: str
) -> datetime | None:
    for interval in timeline:
        if interval.category == category:
            return interval.start
    return None


def seconds_in_category(
    timeline: Sequence[StatusInterval], category: str, until: datetime
) -> float:
    return sum(i.overlap_seconds(until) for i in timeline if i.category == category)


def burndown(
    entries: Sequence[tuple[Sequence[StatusInterval], float | None]],
    start: datetime,
    end: datetime,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Daily remaining issues/points across a sprint, from status timelines.

    An issue counts as remaining on a given day if it existed by then and was
    not in a Done-category status. Issues created mid-sprint appear on the day
    they were created, so unplanned work shows up as the line going *up*.

    Caveat: this walks the issues currently in the sprint. Issues moved out of
    the sprint entirely are not reconstructed, so a sprint that was heavily
    re-scoped will read optimistically.
    """
    now = now or datetime.now(timezone.utc)
    horizon = min(end, now)
    if horizon < start:
        return []

    total_points = sum(points or 0.0 for _, points in entries)
    days = max(1, round((end - start).total_seconds() / 86400))

    points_series: list[dict[str, Any]] = []
    moment = start
    index = 0
    while True:
        remaining_issues = 0
        remaining_points = 0.0
        for timeline, points in entries:
            current = status_at(timeline, moment)
            if current is None or current.category == DONE:
                continue
            remaining_issues += 1
            remaining_points += points or 0.0
        elapsed = index / days if days else 1.0
        points_series.append(
            {
                "date": moment.date().isoformat(),
                "remaining_issues": remaining_issues,
                "remaining_points": round(remaining_points, 2),
                "ideal_points": round(max(0.0, total_points * (1 - elapsed)), 2),
            }
        )
        if moment >= horizon:
            break
        index += 1
        moment = min(start + timedelta(days=index), horizon)
    return points_series


# --------------------------------------------------------------------------
# Issue-level rollup
# --------------------------------------------------------------------------


@dataclass
class IssueMetrics:
    key: str
    summary: str
    issue_type: str
    status: str
    status_category: str
    assignee: str
    assignee_id: str | None
    story_points: float | None
    completed: bool
    completed_at: datetime | None
    carried_over: bool
    in_progress_hours: float | None
    cycle_time_hours: float | None
    lead_time_hours: float | None
    url: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "summary": self.summary,
            "issue_type": self.issue_type,
            "status": self.status,
            "status_category": self.status_category,
            "assignee": self.assignee,
            "story_points": self.story_points,
            "completed": self.completed,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "carried_over": self.carried_over,
            "in_progress_hours": self.in_progress_hours,
            "cycle_time_hours": self.cycle_time_hours,
            "lead_time_hours": self.lead_time_hours,
            "url": self.url,
        }


def sprint_window(sprint: dict[str, Any], now: datetime | None = None) -> datetime:
    """The moment a sprint is judged at: completion, else end, else now.

    Never later than *now*: an active sprint's ``endDate`` is in the future,
    and measuring "time in progress" up to a date that hasn't happened yet
    would report more elapsed time than has actually passed.
    """
    now = now or datetime.now(timezone.utc)
    for key in ("completeDate", "endDate"):
        moment = parse_dt(sprint.get(key))
        if moment:
            return min(moment, now)
    return now


def issue_metrics(
    issue: dict[str, Any],
    *,
    as_of: datetime,
    category_of: Callable[[str], str],
    story_points_field: str | None,
    browse_base: str,
    histories: Sequence[dict[str, Any]] | None = None,
) -> IssueMetrics:
    fields = issue.get("fields") or {}
    created = parse_dt(fields.get("created")) or as_of
    status_name = str((fields.get("status") or {}).get("name") or "")
    if histories is None:
        histories = (issue.get("changelog") or {}).get("histories") or []

    timeline = build_timeline(created, histories, category_of, status_name)
    done_at = completed_at(timeline, as_of)
    started = first_entry_into(timeline, IN_PROGRESS)
    horizon = done_at or as_of

    cycle = None
    if done_at and started and done_at >= started:
        cycle = _hours((done_at - started).total_seconds())
    lead = _hours((done_at - created).total_seconds()) if done_at else None
    in_progress = _hours(seconds_in_category(timeline, IN_PROGRESS, horizon))

    assignee = fields.get("assignee") or {}
    points = fields.get(story_points_field) if story_points_field else None
    if isinstance(points, str):
        try:
            points = float(points)
        except ValueError:
            points = None

    return IssueMetrics(
        key=str(issue.get("key", "")),
        summary=str(fields.get("summary") or ""),
        issue_type=str((fields.get("issuetype") or {}).get("name") or ""),
        status=status_name,
        status_category=category_of(status_name),
        assignee=str(assignee.get("displayName") or "Unassigned"),
        assignee_id=assignee.get("accountId") or assignee.get("name") or None,
        story_points=float(points) if isinstance(points, (int, float)) else None,
        completed=done_at is not None,
        completed_at=done_at,
        carried_over=done_at is None,
        in_progress_hours=in_progress,
        cycle_time_hours=cycle,
        lead_time_hours=lead,
        url=f"{browse_base}/browse/{issue.get('key', '')}",
    )


# --------------------------------------------------------------------------
# Developer-level rollup
# --------------------------------------------------------------------------


@dataclass
class DeveloperSprintStats:
    developer: str
    sprint_id: int
    sprint_name: str
    tickets_total: int = 0
    tickets_completed: int = 0
    tickets_carried_over: int = 0
    points_completed: float = 0.0
    points_total: float = 0.0
    issue_keys: list[str] = field(default_factory=list)
    _in_progress: list[float] = field(default_factory=list, repr=False)
    _cycle: list[float] = field(default_factory=list, repr=False)
    _lead: list[float] = field(default_factory=list, repr=False)

    @property
    def avg_in_progress_hours(self) -> float | None:
        return round(mean(self._in_progress), 2) if self._in_progress else None

    @property
    def avg_cycle_time_hours(self) -> float | None:
        return round(mean(self._cycle), 2) if self._cycle else None

    @property
    def avg_lead_time_hours(self) -> float | None:
        return round(mean(self._lead), 2) if self._lead else None

    def add(self, metrics: IssueMetrics) -> None:
        self.tickets_total += 1
        self.issue_keys.append(metrics.key)
        self.points_total += metrics.story_points or 0.0
        if metrics.completed:
            self.tickets_completed += 1
            self.points_completed += metrics.story_points or 0.0
            if metrics.cycle_time_hours is not None:
                self._cycle.append(metrics.cycle_time_hours)
            if metrics.lead_time_hours is not None:
                self._lead.append(metrics.lead_time_hours)
        else:
            self.tickets_carried_over += 1
        if metrics.in_progress_hours:
            self._in_progress.append(metrics.in_progress_hours)

    def as_dict(self) -> dict[str, Any]:
        return {
            "developer": self.developer,
            "sprint_id": self.sprint_id,
            "sprint": self.sprint_name,
            "tickets_total": self.tickets_total,
            "tickets_completed": self.tickets_completed,
            "tickets_carried_over": self.tickets_carried_over,
            "points_completed": round(self.points_completed, 2),
            "points_total": round(self.points_total, 2),
            "avg_in_progress_hours": self.avg_in_progress_hours,
            "avg_cycle_time_hours": self.avg_cycle_time_hours,
            "avg_lead_time_hours": self.avg_lead_time_hours,
            "issue_keys": self.issue_keys,
        }


def rollup_by_developer(
    per_sprint: Iterable[tuple[dict[str, Any], Iterable[IssueMetrics]]],
    include_unassigned: bool = False,
) -> list[DeveloperSprintStats]:
    """Group issue metrics into one row per (developer, sprint)."""
    rows: dict[tuple[str, int], DeveloperSprintStats] = {}
    for sprint, metrics_list in per_sprint:
        sprint_id = int(sprint.get("id", 0))
        sprint_name = str(sprint.get("name") or f"Sprint {sprint_id}")
        for metrics in metrics_list:
            if metrics.assignee == "Unassigned" and not include_unassigned:
                continue
            key = (metrics.assignee, sprint_id)
            row = rows.get(key)
            if row is None:
                row = DeveloperSprintStats(
                    developer=metrics.assignee,
                    sprint_id=sprint_id,
                    sprint_name=sprint_name,
                )
                rows[key] = row
            row.add(metrics)
    return sorted(rows.values(), key=lambda r: (r.developer.lower(), r.sprint_id))
