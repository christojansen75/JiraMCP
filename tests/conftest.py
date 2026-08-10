from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from jira_confluence_mcp.config import Settings  # noqa: E402

CATEGORIES = {
    "to do": "new",
    "needs refinement": "new",
    "in progress": "indeterminate",
    "in review": "indeterminate",
    "done": "done",
    "closed": "done",
}


def category_of(name: str) -> str:
    return CATEGORIES.get((name or "").lower(), "unknown")


def dt(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


def history(when: str, field: str, from_str: str, to_str: str) -> dict[str, Any]:
    return {
        "created": when,
        "items": [{"field": field, "fromString": from_str, "toString": to_str}],
    }


def issue(
    key: str,
    *,
    status: str = "Done",
    assignee: str | None = "Ada Lovelace",
    points: float | None = 5,
    created: str = "2024-01-01T09:00:00.000+0000",
    summary: str = "Some work",
    issue_type: str = "Story",
    labels: list[str] | None = None,
    description: Any = "details",
    reporter: str | None = "Grace Hopper",
    points_field: str = "customfield_10016",
) -> dict[str, Any]:
    fields: dict[str, Any] = {
        "summary": summary,
        "status": {"name": status},
        "issuetype": {"name": issue_type},
        "created": created,
        "labels": labels if labels is not None else [],
        "description": description,
        points_field: points,
    }
    if assignee:
        fields["assignee"] = {"displayName": assignee, "accountId": assignee.lower()}
    if reporter:
        fields["reporter"] = {"displayName": reporter, "accountId": reporter.lower()}
    return {"key": key, "fields": fields}


@pytest.fixture
def settings() -> Settings:
    return Settings(
        jira_base_url="https://example.atlassian.net",
        confluence_base_url="https://example.atlassian.net/wiki",
        email="tester@example.com",
        api_token="token",
        deployment="cloud",
        default_project_key="SCRUM",
        default_board_id=1,
        default_space_key="TEAM",
        default_parent_page_id=None,
        story_points_field="customfield_10016",
        dor_labels=("DOR",),
        dod_labels=("DOD",),
        refinement_issue_types=("Story", "Bug"),
        timeout=5.0,
        verify=True,
    )
