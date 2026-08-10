"""The tool surface itself: names, descriptions and generated schemas."""

from __future__ import annotations

import httpx
import pytest
import respx

from jira_confluence_mcp import server as srv

EXPECTED_TOOLS = {
    "check_connection",
    "list_sprints",
    "get_sprint_issues",
    "get_developer_sprint_history",
    "get_refinement_readiness_report",
    "publish_confluence_page",
    "check_confluence_capabilities",
}


async def test_every_tool_is_registered_and_described():
    tools = await srv.server.list_tools()
    by_name = {t.name: t for t in tools}
    assert EXPECTED_TOOLS <= set(by_name)
    for tool in tools:
        assert tool.description, f"{tool.name} has no description"
        assert tool.input_schema["type"] == "object"


async def test_required_arguments_are_marked_required():
    by_name = {t.name: t for t in await srv.server.list_tools()}
    assert by_name["get_sprint_issues"].input_schema["required"] == ["sprint_id"]
    assert by_name["get_developer_sprint_history"].input_schema["required"] == [
        "sprint_ids"
    ]
    assert set(by_name["publish_confluence_page"].input_schema["required"]) == {
        "title",
        "body",
    }
    # Everything on the readiness report is optional — defaults come from .env.
    assert not by_name["get_refinement_readiness_report"].input_schema.get("required")


@pytest.fixture(autouse=True)
def _isolated_client(settings, monkeypatch):
    """Point the module-level client at the test settings."""
    from jira_confluence_mcp.atlassian import AtlassianClient

    client = AtlassianClient(settings)
    monkeypatch.setattr(srv, "_client", client)
    yield
    monkeypatch.setattr(srv, "_client", None)


async def test_sprint_ids_are_validated_before_any_request():
    with pytest.raises(ValueError, match="at least one sprint id"):
        await srv.get_developer_sprint_history(sprint_ids=[])
    with pytest.raises(ValueError, match="at most 10 sprints"):
        await srv.get_developer_sprint_history(sprint_ids=list(range(11)))


@respx.mock
async def test_check_connection_reports_a_bad_token_without_raising():
    respx.get(url__regex=r".*/rest/api/3/myself").mock(httpx.Response(401, text="nope"))
    respx.get(url__regex=r".*/wiki/rest/api/space/TEAM").mock(
        httpx.Response(200, json={"name": "Team space"})
    )
    result = await srv.check_connection()
    assert result["jira"]["ok"] is False
    assert "401" in result["jira"]["error"]
    assert result["confluence"] == {"ok": True, "space": "Team space"}


@respx.mock
async def test_list_sprints_offers_boards_when_none_is_configured(monkeypatch):
    from dataclasses import replace

    client = srv._get_client()
    monkeypatch.setattr(client, "settings", replace(client.settings, default_board_id=None))
    respx.get(url__regex=r".*/rest/agile/1\.0/board.*").mock(
        httpx.Response(
            200,
            json={"values": [{"id": 1, "name": "SCRUM board", "type": "scrum"}], "isLast": True},
        )
    )
    result = await srv.list_sprints()
    assert "error" in result
    assert result["available_boards"] == [
        {"id": 1, "name": "SCRUM board", "type": "scrum"}
    ]


@respx.mock
async def test_publish_writes_the_report_and_returns_the_page_url():
    respx.get(url__regex=r".*/rest/api/3/status").mock(
        httpx.Response(
            200, json=[{"name": "Done", "statusCategory": {"key": "done"}}]
        )
    )
    respx.get(url__regex=r".*/rest/agile/1\.0/sprint/7$").mock(
        httpx.Response(200, json={"id": 7, "name": "Sprint 7", "state": "closed"})
    )
    respx.get(url__regex=r".*/rest/agile/1\.0/sprint/7/issue.*").mock(
        httpx.Response(200, json={"total": 0, "issues": []})
    )
    respx.get(url__regex=r".*/wiki/rest/api/content\?.*").mock(
        httpx.Response(200, json={"results": []})
    )
    create = respx.post(url__regex=r".*/wiki/rest/api/content$").mock(
        httpx.Response(
            200,
            json={
                "id": "42",
                "title": "Sprint issues — Sprint 7",
                "_links": {"base": "https://example.atlassian.net/wiki", "webui": "/x/42"},
            },
        )
    )
    result = await srv.get_sprint_issues(sprint_id=7, publish=True)
    assert result["page"] == {
        "action": "created",
        "id": "42",
        "title": "Sprint issues — Sprint 7",
        "url": "https://example.atlassian.net/wiki/x/42",
        "space": "TEAM",
    }
    assert create.call_count == 1


async def test_confluence_storage_is_omitted_unless_asked_for():
    report = {"rows": [], "markdown": "x", "confluence": "<p>big</p>"}
    assert "confluence" not in srv._finalize(dict(report), False)
    assert "confluence" in srv._finalize(dict(report), True)
