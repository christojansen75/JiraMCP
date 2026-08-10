from __future__ import annotations

from dataclasses import replace

import httpx
import pytest
import respx

from jira_confluence_mcp.atlassian import AtlassianClient, AtlassianError


def _issue_page(keys, total, start_at=0):
    return {
        "startAt": start_at,
        "maxResults": 100,
        "total": total,
        "issues": [{"key": key, "fields": {}} for key in keys],
    }


@respx.mock
async def test_agile_paging_walks_every_page(settings):
    route = respx.get(url__regex=r".*/rest/agile/1\.0/sprint/7/issue.*").mock(
        side_effect=[
            httpx.Response(200, json=_issue_page(["A-1", "A-2"], total=3)),
            httpx.Response(200, json=_issue_page(["A-3"], total=3, start_at=2)),
        ]
    )
    async with AtlassianClient(settings) as client:
        issues = await client.get_sprint_issues(7)
    assert [i["key"] for i in issues] == ["A-1", "A-2", "A-3"]
    assert route.call_count == 2


@respx.mock
async def test_basic_auth_header_is_sent(settings):
    respx.get(url__regex=r".*/rest/api/3/myself").mock(
        httpx.Response(200, json={"displayName": "Ada"})
    )
    async with AtlassianClient(settings) as client:
        await client.myself()
    assert respx.calls.last.request.headers["Authorization"].startswith("Basic ")


@respx.mock
async def test_cloud_search_uses_token_paging(settings):
    respx.get(url__regex=r".*/rest/api/3/search/jql.*").mock(
        side_effect=[
            httpx.Response(
                200,
                json={"issues": [{"key": "A-1"}], "nextPageToken": "tok", "isLast": False},
            ),
            httpx.Response(200, json={"issues": [{"key": "A-2"}], "isLast": True}),
        ]
    )
    async with AtlassianClient(settings) as client:
        issues = await client.search_issues("project = SCRUM")
    assert [i["key"] for i in issues] == ["A-1", "A-2"]
    assert respx.calls[1].request.url.params["nextPageToken"] == "tok"


@respx.mock
async def test_search_falls_back_when_the_jql_endpoint_is_absent(settings):
    respx.get(url__regex=r".*/rest/api/3/search/jql.*").mock(httpx.Response(404))
    legacy = respx.get(url__regex=r".*/rest/api/3/search\?.*").mock(
        httpx.Response(200, json=_issue_page(["A-1"], total=1))
    )
    async with AtlassianClient(settings) as client:
        issues = await client.search_issues("project = SCRUM")
        # The fallback sticks: no second probe of the missing endpoint.
        await client.search_issues("project = SCRUM")
    assert [i["key"] for i in issues] == ["A-1"]
    assert legacy.call_count == 2


@respx.mock
async def test_data_center_search_goes_straight_to_api_v2(settings):
    dc = replace(settings, deployment="server")
    legacy = respx.get(url__regex=r".*/rest/api/2/search.*").mock(
        httpx.Response(200, json=_issue_page(["A-1"], total=1))
    )
    async with AtlassianClient(dc) as client:
        await client.search_issues("project = SCRUM")
    assert legacy.call_count == 1


@respx.mock
async def test_story_points_field_is_discovered_by_name(settings):
    unpinned = replace(settings, story_points_field=None)
    respx.get(url__regex=r".*/rest/api/3/field").mock(
        httpx.Response(
            200,
            json=[
                {"id": "summary", "name": "Summary"},
                {"id": "customfield_10033", "name": "Story point estimate"},
            ],
        )
    )
    async with AtlassianClient(unpinned) as client:
        assert await client.story_points_field() == "customfield_10033"
        # cached: no second call
        assert await client.story_points_field() == "customfield_10033"
    assert respx.calls.call_count == 1


@respx.mock
async def test_missing_story_points_field_is_tolerated(settings):
    unpinned = replace(settings, story_points_field=None)
    respx.get(url__regex=r".*/rest/api/3/field").mock(httpx.Response(200, json=[]))
    async with AtlassianClient(unpinned) as client:
        assert await client.story_points_field() is None


@respx.mock
async def test_status_categories_are_lowercased(settings):
    respx.get(url__regex=r".*/rest/api/3/status").mock(
        httpx.Response(
            200,
            json=[
                {"name": "In Progress", "statusCategory": {"key": "indeterminate"}},
                {"name": "Done", "statusCategory": {"key": "done"}},
            ],
        )
    )
    async with AtlassianClient(settings) as client:
        categories = await client.status_categories()
    assert categories == {"in progress": "indeterminate", "done": "done"}


@respx.mock
async def test_changelog_is_paged_until_last(settings):
    respx.get(url__regex=r".*/rest/api/3/issue/A-1/changelog.*").mock(
        side_effect=[
            httpx.Response(200, json={"values": [{"id": "1"}], "total": 2, "isLast": False}),
            httpx.Response(200, json={"values": [{"id": "2"}], "total": 2, "isLast": True}),
        ]
    )
    async with AtlassianClient(settings) as client:
        entries = await client.get_changelog("A-1")
    assert [e["id"] for e in entries] == ["1", "2"]


@respx.mock
async def test_upsert_creates_a_page_when_the_title_is_free(settings):
    respx.get(url__regex=r".*/wiki/rest/api/content\?.*").mock(
        httpx.Response(200, json={"results": []})
    )
    create = respx.post(url__regex=r".*/wiki/rest/api/content$").mock(
        httpx.Response(
            200,
            json={
                "id": "123",
                "title": "Report",
                "_links": {"base": "https://example.atlassian.net/wiki", "webui": "/x/1"},
            },
        )
    )
    async with AtlassianClient(settings) as client:
        page = await client.upsert_page("TEAM", "Report", "<p>hi</p>")
    assert page["_action"] == "created"
    assert page["_url"] == "https://example.atlassian.net/wiki/x/1"
    import json as _json

    payload = _json.loads(create.calls.last.request.read())
    assert payload["space"]["key"] == "TEAM"
    assert payload["body"]["storage"] == {
        "value": "<p>hi</p>",
        "representation": "storage",
    }


@respx.mock
async def test_upsert_bumps_the_version_of_an_existing_page(settings):
    respx.get(url__regex=r".*/wiki/rest/api/content\?.*").mock(
        httpx.Response(
            200, json={"results": [{"id": "999", "version": {"number": 4}}]}
        )
    )
    update = respx.put(url__regex=r".*/wiki/rest/api/content/999").mock(
        httpx.Response(200, json={"id": "999", "title": "Report"})
    )
    async with AtlassianClient(settings) as client:
        page = await client.upsert_page("TEAM", "Report", "<p>hi</p>")
    assert page["_action"] == "updated"
    import json as _json

    assert _json.loads(update.calls.last.request.read())["version"]["number"] == 5


@respx.mock
async def test_rate_limit_is_retried(settings):
    route = respx.get(url__regex=r".*/rest/api/3/myself").mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": "0"}),
            httpx.Response(200, json={"displayName": "Ada"}),
        ]
    )
    async with AtlassianClient(settings) as client:
        assert (await client.myself())["displayName"] == "Ada"
    assert route.call_count == 2


@respx.mock
async def test_client_errors_surface_with_status_and_body(settings):
    respx.get(url__regex=r".*/rest/api/3/myself").mock(
        httpx.Response(401, text="Unauthorized")
    )
    async with AtlassianClient(settings) as client:
        with pytest.raises(AtlassianError) as exc:
            await client.myself()
    assert exc.value.status == 401
    assert "Unauthorized" in str(exc.value)


@respx.mock
async def test_installed_apps_returns_none_when_not_admin(settings):
    respx.get(url__regex=r".*/wiki/rest/plugins/1\.0/.*").mock(httpx.Response(403))
    async with AtlassianClient(settings) as client:
        assert await client.installed_apps() is None
