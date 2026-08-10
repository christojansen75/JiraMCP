"""Thin async REST client for Jira and Confluence.

Deliberately tolerant of the Cloud/Data Center split, because the code is
developed against a personal Cloud site and later repointed at a corporate
instance that is quite likely Data Center:

* Jira search falls back from the Cloud-only ``/rest/api/3/search/jql``
  (token paging) to the classic ``/rest/api/2/search`` (offset paging).
* User identity is ``accountId`` on Cloud and ``name``/``key`` on DC.
* Confluence lives under ``/wiki`` on Cloud and at the root on DC.
"""

from __future__ import annotations

import asyncio
import base64
import logging
from typing import Any, Iterable, Sequence

import httpx

from .config import Settings

log = logging.getLogger(__name__)

_MAX_ATTEMPTS = 3
_PAGE_SIZE = 100
_MAX_PAGES = 100  # guard against an endpoint that never reports isLast/total


class AtlassianError(RuntimeError):
    """A non-recoverable HTTP error from Jira or Confluence."""

    def __init__(self, status: int, url: str, body: str) -> None:
        self.status = status
        self.url = url
        self.body = body
        snippet = body if len(body) <= 500 else body[:500] + "…"
        super().__init__(f"{status} from {url}: {snippet}")


class AtlassianClient:
    """Shared HTTP plumbing plus the handful of endpoints the tools need."""

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None):
        self.settings = settings
        token = base64.b64encode(
            f"{settings.email}:{settings.api_token}".encode()
        ).decode()
        self._client = client or httpx.AsyncClient(
            timeout=settings.timeout,
            verify=settings.verify,
            follow_redirects=True,
            headers={
                "Authorization": f"Basic {token}",
                "Accept": "application/json",
                "Content-Type": "application/json",
                "X-Atlassian-Token": "no-check",
            },
        )
        self._owns_client = client is None
        self._search_style: str | None = None
        self._field_cache: list[dict[str, Any]] | None = None
        self._status_cache: dict[str, str] | None = None
        self._story_points_field: str | None = settings.story_points_field

    async def __aenter__(self) -> "AtlassianClient":
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    # ------------------------------------------------------------------ HTTP

    async def _request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any | None = None,
        allow_status: Sequence[int] = (),
    ) -> Any:
        last_exc: Exception | None = None
        for attempt in range(1, _MAX_ATTEMPTS + 1):
            try:
                response = await self._client.request(
                    method, url, params=params, json=json
                )
            except httpx.HTTPError as exc:  # network/TLS level
                last_exc = exc
                if attempt == _MAX_ATTEMPTS:
                    raise AtlassianError(0, url, f"transport error: {exc}") from exc
                await asyncio.sleep(2**attempt * 0.5)
                continue

            if response.status_code in allow_status:
                return None
            if response.status_code == 429 or response.status_code >= 500:
                if attempt == _MAX_ATTEMPTS:
                    raise AtlassianError(response.status_code, url, response.text)
                delay = _retry_after(response) or (2**attempt * 0.5)
                log.warning(
                    "%s %s -> %s, retrying in %.1fs",
                    method,
                    url,
                    response.status_code,
                    delay,
                )
                await asyncio.sleep(delay)
                continue
            if response.status_code >= 400:
                raise AtlassianError(response.status_code, url, response.text)

            if not response.content:
                return None
            try:
                return response.json()
            except ValueError:
                return response.text
        raise AtlassianError(0, url, f"exhausted retries: {last_exc}")  # pragma: no cover

    # ------------------------------------------------------------------ Jira

    def _jira(self, path: str) -> str:
        return self.settings.jira_url(path)

    def _api(self, path: str) -> str:
        """Version-aware /rest/api/{2,3} path."""
        return self._jira(f"/rest/api/{self.settings.jira_api_version}{path}")

    async def myself(self) -> dict[str, Any]:
        return await self._request("GET", self._api("/myself"))

    async def get_fields(self) -> list[dict[str, Any]]:
        if self._field_cache is None:
            self._field_cache = await self._request("GET", self._api("/field")) or []
        return self._field_cache

    async def status_categories(self) -> dict[str, str]:
        """Map lower-cased status name -> status category key.

        Category keys are Jira's own: ``new`` (to do), ``indeterminate``
        (in progress), ``done``.
        """
        if self._status_cache is None:
            statuses = await self._request("GET", self._api("/status")) or []
            self._status_cache = {
                str(s.get("name", "")).lower(): str(
                    (s.get("statusCategory") or {}).get("key", "unknown")
                )
                for s in statuses
            }
        return self._status_cache

    async def story_points_field(self) -> str | None:
        """Resolve the story-points custom field id.

        The id differs per instance (``customfield_10016`` on many Cloud
        sites, something else on DC), so discover it by name unless pinned
        in config.
        """
        if self._story_points_field:
            return self._story_points_field
        wanted = ("story points", "story point estimate", "story points estimate")
        fields = await self.get_fields()
        by_name = {str(f.get("name", "")).lower(): f for f in fields}
        for name in wanted:
            field = by_name.get(name)
            if field:
                self._story_points_field = str(field["id"])
                return self._story_points_field
        log.warning("no story points field found; story points will be reported as null")
        return None

    async def get_sprint(self, sprint_id: int) -> dict[str, Any]:
        return await self._request("GET", self._jira(f"/rest/agile/1.0/sprint/{sprint_id}"))

    async def list_board_sprints(
        self, board_id: int, state: str | None = None
    ) -> list[dict[str, Any]]:
        return await self._paged_agile(
            self._jira(f"/rest/agile/1.0/board/{board_id}/sprint"),
            params={"state": state} if state else None,
        )

    async def list_boards(self, project_key: str | None = None) -> list[dict[str, Any]]:
        params = {"projectKeyOrId": project_key} if project_key else None
        return await self._paged_agile(self._jira("/rest/agile/1.0/board"), params=params)

    async def get_sprint_issues(
        self,
        sprint_id: int,
        *,
        jql: str | None = None,
        fields: Iterable[str] | None = None,
        expand: str | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {}
        if jql:
            params["jql"] = jql
        if fields:
            params["fields"] = ",".join(fields)
        if expand:
            params["expand"] = expand
        return await self._paged_agile(
            self._jira(f"/rest/agile/1.0/sprint/{sprint_id}/issue"),
            params=params,
            key="issues",
        )

    async def get_board_backlog(
        self,
        board_id: int,
        *,
        jql: str | None = None,
        fields: Iterable[str] | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {}
        if jql:
            params["jql"] = jql
        if fields:
            params["fields"] = ",".join(fields)
        return await self._paged_agile(
            self._jira(f"/rest/agile/1.0/board/{board_id}/backlog"),
            params=params,
            key="issues",
        )

    async def _paged_agile(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        key: str = "values",
    ) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        start_at = 0
        for _ in range(_MAX_PAGES):
            page_params = dict(params or {})
            page_params.update({"startAt": start_at, "maxResults": _PAGE_SIZE})
            data = await self._request("GET", url, params=page_params) or {}
            batch = data.get(key) or []
            out.extend(batch)
            if data.get("isLast") is True or not batch:
                break
            start_at += len(batch)
            total = data.get("total")
            if isinstance(total, int) and start_at >= total:
                break
        else:
            log.warning("stopped paging %s after %s pages", url, _MAX_PAGES)
        return out

    async def search_issues(
        self,
        jql: str,
        *,
        fields: Iterable[str] | None = None,
        expand: str | None = None,
        limit: int = 500,
    ) -> list[dict[str, Any]]:
        """JQL search, transparently handling the Cloud/DC endpoint split."""
        field_list = list(fields) if fields else ["*navigable"]
        if self._search_style is None:
            self._search_style = "jql" if self.settings.is_cloud else "legacy"

        if self._search_style == "jql":
            try:
                return await self._search_jql(jql, field_list, expand, limit)
            except AtlassianError as exc:
                if exc.status not in (404, 405, 410):
                    raise
                log.info("/search/jql unavailable (%s); falling back to /search", exc.status)
                self._search_style = "legacy"
        return await self._search_legacy(jql, field_list, expand, limit)

    async def _search_jql(
        self, jql: str, fields: list[str], expand: str | None, limit: int
    ) -> list[dict[str, Any]]:
        url = self._jira("/rest/api/3/search/jql")
        out: list[dict[str, Any]] = []
        token: str | None = None
        while len(out) < limit:
            params: dict[str, Any] = {
                "jql": jql,
                "fields": ",".join(fields),
                "maxResults": min(_PAGE_SIZE, limit - len(out)),
            }
            if expand:
                params["expand"] = expand
            if token:
                params["nextPageToken"] = token
            data = await self._request("GET", url, params=params) or {}
            out.extend(data.get("issues") or [])
            token = data.get("nextPageToken")
            if data.get("isLast") or not token:
                break
        return out[:limit]

    async def _search_legacy(
        self, jql: str, fields: list[str], expand: str | None, limit: int
    ) -> list[dict[str, Any]]:
        url = self._api("/search")
        out: list[dict[str, Any]] = []
        while len(out) < limit:
            params: dict[str, Any] = {
                "jql": jql,
                "fields": ",".join(fields),
                "startAt": len(out),
                "maxResults": min(_PAGE_SIZE, limit - len(out)),
            }
            if expand:
                params["expand"] = expand
            data = await self._request("GET", url, params=params) or {}
            batch = data.get("issues") or []
            out.extend(batch)
            total = data.get("total", 0)
            if not batch or len(out) >= total:
                break
        return out[:limit]

    async def get_changelog(self, issue_key: str) -> list[dict[str, Any]]:
        """Full changelog for one issue (the ``expand=changelog`` copy caps at 100)."""
        url = self._api(f"/issue/{issue_key}/changelog")
        out: list[dict[str, Any]] = []
        start_at = 0
        for _ in range(_MAX_PAGES):
            data = (
                await self._request(
                    "GET", url, params={"startAt": start_at, "maxResults": _PAGE_SIZE}
                )
                or {}
            )
            batch = data.get("values") or data.get("histories") or []
            out.extend(batch)
            if data.get("isLast") is True or not batch:
                break
            start_at += len(batch)
            total = data.get("total")
            if isinstance(total, int) and start_at >= total:
                break
        return out

    async def get_comments(self, issue_key: str) -> list[dict[str, Any]]:
        url = self._api(f"/issue/{issue_key}/comment")
        out: list[dict[str, Any]] = []
        start_at = 0
        for _ in range(_MAX_PAGES):
            data = (
                await self._request(
                    "GET", url, params={"startAt": start_at, "maxResults": _PAGE_SIZE}
                )
                or {}
            )
            batch = data.get("comments") or []
            out.extend(batch)
            total = data.get("total", 0)
            start_at += len(batch)
            if not batch or start_at >= total:
                break
        return out

    # ------------------------------------------------------------ Confluence

    def _conf(self, path: str) -> str:
        return self.settings.confluence_url(path)

    async def find_page(self, space_key: str, title: str) -> dict[str, Any] | None:
        data = await self._request(
            "GET",
            self._conf("/rest/api/content"),
            params={
                "spaceKey": space_key,
                "title": title,
                "type": "page",
                "expand": "version",
                "limit": 1,
            },
        )
        results = (data or {}).get("results") or []
        return results[0] if results else None

    async def create_page(
        self,
        space_key: str,
        title: str,
        storage: str,
        parent_id: str | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "type": "page",
            "title": title,
            "space": {"key": space_key},
            "body": {"storage": {"value": storage, "representation": "storage"}},
        }
        if parent_id:
            body["ancestors"] = [{"id": str(parent_id)}]
        return await self._request("POST", self._conf("/rest/api/content"), json=body)

    async def update_page(
        self, page_id: str, title: str, storage: str, version: int
    ) -> dict[str, Any]:
        body = {
            "id": str(page_id),
            "type": "page",
            "title": title,
            "version": {"number": version + 1, "message": "Updated by jira-confluence-mcp"},
            "body": {"storage": {"value": storage, "representation": "storage"}},
        }
        return await self._request(
            "PUT", self._conf(f"/rest/api/content/{page_id}"), json=body
        )

    async def upsert_page(
        self,
        space_key: str,
        title: str,
        storage: str,
        parent_id: str | None = None,
    ) -> dict[str, Any]:
        existing = await self.find_page(space_key, title)
        if existing:
            version = int((existing.get("version") or {}).get("number", 1))
            page = await self.update_page(existing["id"], title, storage, version)
            page["_action"] = "updated"
        else:
            page = await self.create_page(space_key, title, storage, parent_id)
            page["_action"] = "created"
        page["_url"] = self._page_url(page)
        return page

    def _page_url(self, page: dict[str, Any]) -> str:
        links = page.get("_links") or {}
        webui = links.get("webui")
        if webui:
            base = links.get("base") or self.settings.confluence_base_url
            return f"{base}{webui}"
        return f"{self.settings.confluence_base_url}/pages/viewpage.action?pageId={page.get('id')}"

    async def confluence_space(self, space_key: str) -> dict[str, Any] | None:
        return await self._request(
            "GET",
            self._conf(f"/rest/api/space/{space_key}"),
            allow_status=(404,),
        )

    async def installed_apps(self) -> list[dict[str, Any]] | None:
        """Confluence app inventory via UPM. Returns None if not permitted.

        Used to answer "is the Table Filter macro available here?" without
        guessing. Requires admin rights on most instances, so a None result
        means "ask an admin", not "not installed".
        """
        data = await self._request(
            "GET",
            self._conf("/rest/plugins/1.0/"),
            params={"os_authType": "basic"},
            allow_status=(401, 403, 404),
        )
        if data is None:
            return None
        return (data or {}).get("plugins") or []


def _retry_after(response: httpx.Response) -> float | None:
    raw = response.headers.get("Retry-After")
    if not raw:
        return None
    try:
        return float(raw)
    except ValueError:
        return None
