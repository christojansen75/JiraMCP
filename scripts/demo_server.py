"""Run the dashboard against synthetic data — no Jira account needed.

This exists so you can see the dashboard working before wiring credentials,
and so the UI can be developed offline. It swaps *only* the HTTP client:
every number on screen is still produced by the real report builders in
``reports.py`` / ``dashboard.py``, including changelog parsing, so this is a
genuine exercise of the stack rather than canned screenshots.

    python scripts/demo_server.py            # http://127.0.0.1:8000

Do not use this for anything real — the data is invented.
"""

from __future__ import annotations

import random
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from jira_confluence_mcp import api  # noqa: E402
from jira_confluence_mcp.config import Settings  # noqa: E402

BASE = "https://demo.atlassian.net"
POINTS_FIELD = "customfield_10016"

SETTINGS = Settings(
    jira_base_url=BASE,
    confluence_base_url=f"{BASE}/wiki",
    email="demo@example.com",
    api_token="demo",
    deployment="cloud",
    default_project_key="SCRUM",
    default_board_id=1,
    default_space_key="TEAM",
    default_parent_page_id=None,
    story_points_field=POINTS_FIELD,
    dor_labels=("DOR",),
    dod_labels=("DOD",),
    refinement_issue_types=("Story", "Bug", "Task"),
    timeout=30.0,
    verify=True,
)

DEVELOPERS = [
    "Ada Lovelace",
    "Grace Hopper",
    "Alan Turing",
    "Katherine Johnson",
    "Linus Nilsson",
    "Margaret Hamilton",
]
STATUSES = [
    ("To Do", "new"),
    ("Needs Refinement", "new"),
    ("In Progress", "indeterminate"),
    ("In Review", "indeterminate"),
    ("Done", "done"),
]
SUMMARIES = [
    "Rework the login redirect after SSO",
    "Batch the nightly export job",
    "Fix flaky checkout integration test",
    "Add retry to the payment webhook",
    "Migrate the audit table to partitions",
    "Tidy the onboarding empty states",
    "Cache the pricing lookup",
    "Handle timezone drift in the scheduler",
    "Split the notification service config",
    "Trim the bundle on the settings page",
    "Document the release rollback path",
    "Deduplicate the customer importer",
]


def _iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%S.000+0000")


class DemoData:
    """Generates a plausible three-sprint history with changelogs."""

    def __init__(self, seed: int = 7) -> None:
        self.random = random.Random(seed)
        self.now = datetime.now(timezone.utc)
        self.sprints: list[dict[str, Any]] = []
        self.issues_by_sprint: dict[int, list[dict[str, Any]]] = {}
        self.comments: dict[str, list[dict[str, Any]]] = {}
        self.backlog: list[dict[str, Any]] = []
        self._counter = 100
        self._build()

    # -- generation --------------------------------------------------------

    def _build(self) -> None:
        # Three sprints: two closed, one active and mid-flight.
        current_start = self.now - timedelta(days=6)
        for index, offset in enumerate([-34, -20, -6]):
            start = self.now + timedelta(days=offset)
            end = start + timedelta(days=14)
            active = offset == -6
            sprint = {
                "id": 10 + index,
                "name": f"Sprint {23 + index}",
                "state": "active" if active else "closed",
                "startDate": _iso(start),
                "endDate": _iso(end),
                "completeDate": None if active else _iso(end),
                "originBoardId": 1,
            }
            self.sprints.append(sprint)
            self.issues_by_sprint[sprint["id"]] = [
                self._make_issue(sprint, start, end, active)
                for _ in range(self.random.randint(11, 16))
            ]
        self.backlog = [self._make_backlog_issue() for _ in range(14)]
        _ = current_start

    def _next_key(self) -> str:
        self._counter += 1
        return f"SCRUM-{self._counter}"

    def _make_issue(
        self, sprint: dict[str, Any], start: datetime, end: datetime, active: bool
    ) -> dict[str, Any]:
        key = self._next_key()
        assignee = self.random.choice(DEVELOPERS)
        created = start - timedelta(days=self.random.randint(1, 12))
        horizon = min(self.now, end)

        # Most work finishes; some carries over, a little never starts.
        roll = self.random.random()
        finishes = roll < (0.55 if active else 0.78)
        starts = roll < 0.9

        histories: list[dict[str, Any]] = []
        status = "To Do"
        started_at: datetime | None = None
        if starts:
            started_at = start + timedelta(
                hours=self.random.randint(2, max(3, int((horizon - start).total_seconds() // 3600) or 3))
            )
            if started_at < horizon:
                histories.append(self._transition(started_at, "To Do", "In Progress"))
                status = "In Progress"
            else:
                started_at = None
        if finishes and started_at:
            review_at = started_at + timedelta(hours=self.random.randint(6, 70))
            done_at = review_at + timedelta(hours=self.random.randint(2, 30))
            if done_at < horizon:
                histories.append(self._transition(review_at, "In Progress", "In Review"))
                histories.append(self._transition(done_at, "In Review", "Done"))
                status = "Done"
            elif review_at < horizon:
                histories.append(self._transition(review_at, "In Progress", "In Review"))
                status = "In Review"

        points = self.random.choice([1, 2, 3, 3, 5, 5, 8, None])
        issue = {
            "key": key,
            "fields": {
                "summary": self.random.choice(SUMMARIES),
                "status": {"name": status},
                "issuetype": {"name": self.random.choice(["Story", "Story", "Bug", "Task"])},
                "assignee": {"displayName": assignee, "accountId": assignee.lower()},
                "reporter": {"displayName": "Priya Raman", "accountId": "priya"},
                "created": _iso(created),
                "updated": _iso(horizon),
                "labels": self._labels(),
                "description": "Demo description.",
                POINTS_FIELD: points,
            },
            "changelog": {"total": len(histories), "histories": histories},
        }
        self.comments[key] = self._make_comments(assignee, start, horizon, status)
        return issue

    def _make_backlog_issue(self) -> dict[str, Any]:
        key = self._next_key()
        created = self.now - timedelta(days=self.random.randint(3, 60))
        return {
            "key": key,
            "fields": {
                "summary": self.random.choice(SUMMARIES),
                "status": {"name": self.random.choice(["To Do", "Needs Refinement"])},
                "issuetype": {"name": self.random.choice(["Story", "Story", "Bug"])},
                "assignee": (
                    {"displayName": self.random.choice(DEVELOPERS)}
                    if self.random.random() < 0.5
                    else None
                ),
                "reporter": {"displayName": "Priya Raman"},
                "created": _iso(created),
                "labels": self._labels(bias_unrefined=True),
                "description": "" if self.random.random() < 0.35 else "Some detail.",
                POINTS_FIELD: self.random.choice([None, None, 3, 5, 8]),
            },
            "changelog": {"total": 0, "histories": []},
        }

    def _labels(self, bias_unrefined: bool = False) -> list[str]:
        # Backlog items are less likely to be refined than sprint items, but
        # some are fully ready so the readiness report isn't all-or-nothing.
        threshold = 0.6 if bias_unrefined else 0.85
        labels: list[str] = []
        if self.random.random() < threshold:
            labels.append("DOR")
        if self.random.random() < threshold:
            labels.append("DOD")
        return labels

    def _transition(self, when: datetime, from_status: str, to_status: str) -> dict[str, Any]:
        return {
            "created": _iso(when),
            "items": [
                {"field": "status", "fromString": from_status, "toString": to_status}
            ],
        }

    def _make_comments(
        self, assignee: str, start: datetime, horizon: datetime, status: str
    ) -> list[dict[str, Any]]:
        if status == "To Do":
            return []
        comments = []
        # Most people post daily; a few go quiet, which is the point of the
        # Quiet work page — so make sure the demo actually shows some.
        quiet = self.random.random() < 0.4
        last = horizon - timedelta(
            days=self.random.uniform(1.5, 6) if quiet else self.random.uniform(0, 0.8)
        )
        moment = start
        while moment < last:
            comments.append(
                {
                    "created": _iso(moment),
                    "author": {"displayName": assignee},
                    "body": "Progress update.",
                }
            )
            moment += timedelta(days=1)
        comments.append(
            {"created": _iso(last), "author": {"displayName": assignee}, "body": "Update."}
        )
        return comments


class DemoClient:
    """Duck-typed stand-in for AtlassianClient, backed by DemoData."""

    def __init__(self, data: DemoData) -> None:
        self.data = data
        self.settings = SETTINGS
        self._pages: dict[str, dict[str, Any]] = {}

    async def aclose(self) -> None:
        return None

    async def myself(self) -> dict[str, Any]:
        return {"displayName": "Demo Lead", "accountId": "demo"}

    async def story_points_field(self) -> str:
        return POINTS_FIELD

    async def status_categories(self) -> dict[str, str]:
        return {name.lower(): category for name, category in STATUSES}

    async def list_boards(self, project_key: str | None = None) -> list[dict[str, Any]]:
        return [{"id": 1, "name": "SCRUM board (demo)", "type": "scrum"}]

    async def list_board_sprints(
        self, board_id: int, state: str | None = None
    ) -> list[dict[str, Any]]:
        wanted = {s.strip() for s in (state or "").split(",") if s.strip()}
        return [s for s in self.data.sprints if not wanted or s["state"] in wanted]

    async def get_sprint(self, sprint_id: int) -> dict[str, Any]:
        for sprint in self.data.sprints:
            if sprint["id"] == sprint_id:
                return sprint
        raise KeyError(f"no demo sprint {sprint_id}")

    async def get_sprint_issues(self, sprint_id: int, **kwargs: Any) -> list[dict[str, Any]]:
        issues = self.data.issues_by_sprint.get(sprint_id, [])
        jql = kwargs.get("jql") or ""
        if "status in (" in jql:
            wanted = {
                part.strip().strip('"')
                for part in jql.split("status in (", 1)[1].split(")", 1)[0].split(",")
            }
            issues = [i for i in issues if i["fields"]["status"]["name"] in wanted]
        return issues

    async def get_board_backlog(self, board_id: int, **kwargs: Any) -> list[dict[str, Any]]:
        return self.data.backlog

    async def search_issues(self, jql: str, **kwargs: Any) -> list[dict[str, Any]]:
        return self.data.backlog

    async def get_changelog(self, issue_key: str) -> list[dict[str, Any]]:
        for issues in self.data.issues_by_sprint.values():
            for issue in issues:
                if issue["key"] == issue_key:
                    return issue["changelog"]["histories"]
        return []

    async def get_comments(self, issue_key: str) -> list[dict[str, Any]]:
        return self.data.comments.get(issue_key, [])

    async def upsert_page(
        self, space_key: str, title: str, storage: str, parent_id: str | None = None
    ) -> dict[str, Any]:
        action = "updated" if title in self._pages else "created"
        page = {
            "id": str(4000 + len(self._pages)),
            "title": title,
            "_action": action,
            "_url": f"{BASE}/wiki/spaces/{space_key}/pages/demo",
        }
        self._pages[title] = page
        return page

    async def confluence_space(self, space_key: str) -> dict[str, Any]:
        return {"name": "Team space (demo)"}


def main() -> None:
    import uvicorn

    api._client = DemoClient(DemoData())  # type: ignore[assignment]
    api.cache.clear()
    print("Demo API on http://127.0.0.1:8000 — synthetic data, no Jira involved.")
    uvicorn.run(api.app, host="127.0.0.1", port=8000, log_level="warning")


if __name__ == "__main__":
    main()
