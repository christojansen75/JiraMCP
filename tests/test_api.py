"""HTTP API: caching, error mapping, argument parsing, publish safety."""

from __future__ import annotations

import asyncio

import httpx
import pytest
import respx
from conftest import issue
from fastapi import HTTPException
from fastapi.testclient import TestClient

from jira_confluence_mcp import api
from jira_confluence_mcp.atlassian import AtlassianClient

STATUSES = [
    {"name": "To Do", "statusCategory": {"key": "new"}},
    {"name": "In Progress", "statusCategory": {"key": "indeterminate"}},
    {"name": "Done", "statusCategory": {"key": "done"}},
]


@pytest.fixture(autouse=True)
def _wired(settings, monkeypatch):
    monkeypatch.setattr(api, "_client", AtlassianClient(settings))
    api.cache.clear()
    yield
    monkeypatch.setattr(api, "_client", None)
    api.cache.clear()


# ------------------------------------------------------------------ TTL cache


async def test_cache_serves_the_second_call_without_refetching():
    calls = 0

    async def factory():
        nonlocal calls
        calls += 1
        return calls

    cache = api.TTLCache(ttl=60)
    assert await cache.get_or_set("k", factory) == 1
    assert await cache.get_or_set("k", factory) == 1
    assert calls == 1


async def test_cache_refresh_forces_a_refetch():
    calls = 0

    async def factory():
        nonlocal calls
        calls += 1
        return calls

    cache = api.TTLCache(ttl=60)
    await cache.get_or_set("k", factory)
    assert await cache.get_or_set("k", factory, refresh=True) == 2


async def test_expired_entries_are_refetched():
    calls = 0

    async def factory():
        nonlocal calls
        calls += 1
        return calls

    cache = api.TTLCache(ttl=0)
    await cache.get_or_set("k", factory)
    await cache.get_or_set("k", factory)
    assert calls == 2


async def test_concurrent_callers_do_not_stampede():
    calls = 0

    async def factory():
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.01)
        return calls

    cache = api.TTLCache(ttl=60)
    results = await asyncio.gather(*(cache.get_or_set("k", factory) for _ in range(5)))
    assert calls == 1
    assert results == [1, 1, 1, 1, 1]


# ------------------------------------------------------------- error handling


@respx.mock
async def test_upstream_401_is_passed_through_not_masked_as_500():
    respx.get(url__regex=r".*/rest/agile/1\.0/board.*").mock(
        httpx.Response(401, text="Unauthorized")
    )
    with pytest.raises(HTTPException) as exc:
        await api.boards()
    assert exc.value.status_code == 401


@respx.mock
async def test_a_bad_argument_becomes_a_400(monkeypatch):
    """With no board and no project configured, refinement has no scope."""
    from dataclasses import replace

    client = api.get_client()
    monkeypatch.setattr(
        client,
        "settings",
        replace(client.settings, default_board_id=None, default_project_key=None),
    )
    respx.get(url__regex=r".*/rest/api/3/status").mock(httpx.Response(200, json=STATUSES))
    with pytest.raises(HTTPException) as exc:
        await api.refinement(board_id=None, project_key=None)
    assert exc.value.status_code == 400
    assert "board_id or project_key" in exc.value.detail


@respx.mock
async def test_configured_defaults_are_used_when_arguments_are_omitted():
    respx.get(url__regex=r".*/rest/api/3/status").mock(httpx.Response(200, json=STATUSES))
    backlog = respx.get(url__regex=r".*/rest/agile/1\.0/board/1/backlog.*").mock(
        httpx.Response(200, json={"total": 1, "issues": [issue("SCRUM-1", points=None)]})
    )
    report = await api.refinement()
    assert backlog.call_count == 1
    assert report["not_ready"] == 1


async def test_developer_history_rejects_empty_and_oversized_requests():
    with pytest.raises(HTTPException) as empty:
        await api.developer_history(sprint_ids="")
    assert empty.value.status_code == 400

    with pytest.raises(HTTPException) as too_many:
        await api.developer_history(sprint_ids=",".join(str(i) for i in range(11)))
    assert too_many.value.status_code == 400
    assert "at most 10" in too_many.value.detail


async def test_non_numeric_sprint_ids_are_rejected():
    with pytest.raises(HTTPException) as exc:
        await api.developer_history(sprint_ids="7,not-a-number")
    assert exc.value.status_code == 400


def test_csv_helpers():
    assert api._csv_ints("1, 2 ,3") == [1, 2, 3]
    assert api._csv_ints(None) == []
    assert api._csv("a, b") == ["a", "b"]
    assert api._csv("  ") is None


# ------------------------------------------------------------------- payloads


@respx.mock
async def test_sprint_health_response_omits_the_confluence_blob():
    respx.get(url__regex=r".*/rest/api/3/status").mock(httpx.Response(200, json=STATUSES))
    respx.get(url__regex=r".*/rest/agile/1\.0/sprint/7$").mock(
        httpx.Response(200, json={"id": 7, "name": "Sprint 7", "state": "active"})
    )
    respx.get(url__regex=r".*/rest/agile/1\.0/sprint/7/issue.*").mock(
        httpx.Response(200, json={"total": 1, "issues": [issue("SCRUM-1")]})
    )
    payload = await api.sprint_health(7)
    assert "confluence" not in payload
    assert payload["totals"]["issues"] == 1
    assert "markdown" in payload


@respx.mock
async def test_repeat_requests_hit_the_cache_not_jira():
    statuses = respx.get(url__regex=r".*/rest/api/3/status").mock(
        httpx.Response(200, json=STATUSES)
    )
    respx.get(url__regex=r".*/rest/agile/1\.0/sprint/7$").mock(
        httpx.Response(200, json={"id": 7, "name": "Sprint 7", "state": "active"})
    )
    sprint_issues = respx.get(url__regex=r".*/rest/agile/1\.0/sprint/7/issue.*").mock(
        httpx.Response(200, json={"total": 1, "issues": [issue("SCRUM-1")]})
    )
    await api.sprint_health(7)
    await api.sprint_health(7)
    assert sprint_issues.call_count == 1

    await api.sprint_health(7, refresh=True)
    assert sprint_issues.call_count == 2
    # Status categories are cached on the client itself, not just per request.
    assert statuses.call_count == 1


# -------------------------------------------------------------------- routing


def test_routes_are_registered():
    paths = {route.path for route in api.app.routes}
    assert {
        "/api/health",
        "/api/boards",
        "/api/sprints",
        "/api/sprints/{sprint_id}/health",
        "/api/sprints/{sprint_id}/issues",
        "/api/developer-history",
        "/api/refinement",
        "/api/stale",
        "/api/publish",
    } <= paths


def test_publish_takes_a_report_kind_not_raw_markup():
    """Guard: the browser must not be able to post arbitrary Confluence XHTML."""
    fields = api.PublishRequest.model_fields
    assert "body" not in fields
    assert "confluence" not in fields
    assert set(fields["kind"].annotation.__args__) == {
        "sprint_health",
        "sprint_issues",
        "developer_history",
        "refinement",
        "stale",
    }


def test_unknown_publish_kind_is_rejected_by_validation():
    with TestClient(api.app) as client:
        response = client.post("/api/publish", json={"kind": "arbitrary_html"})
    assert response.status_code == 422


def test_cors_is_limited_to_the_local_dev_server():
    origins = next(
        m.kwargs["allow_origins"]
        for m in api.app.user_middleware
        if m.cls.__name__ == "CORSMiddleware"
    )
    assert origins == ["http://localhost:4200", "http://127.0.0.1:4200"]
    assert "*" not in origins
