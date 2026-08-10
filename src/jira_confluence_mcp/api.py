"""HTTP API for the dashboard front end.

The MCP server speaks stdio, which a browser cannot, so the same report
builders are also exposed over HTTP here. Both surfaces call identical
functions in :mod:`reports` / :mod:`dashboard` — there is no second
implementation of any metric.

Jira is slow and rate-limited, so every read goes through a short TTL
cache. Pass ``?refresh=true`` to force a re-fetch.

Run with::

    python -m jira_confluence_mcp.api            # http://127.0.0.1:8000
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import time
from contextlib import asynccontextmanager
from typing import Annotated, Any, Awaitable, Callable, Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from .atlassian import AtlassianClient, AtlassianError
from .config import ConfigError, get_settings
from . import dashboard, reports

log = logging.getLogger(__name__)

DEFAULT_TTL = 120.0


class TTLCache:
    """Tiny async TTL cache with per-key locking to avoid stampedes."""

    def __init__(self, ttl: float = DEFAULT_TTL) -> None:
        self.ttl = ttl
        self._entries: dict[str, tuple[float, Any]] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    async def get_or_set(
        self, key: str, factory: Callable[[], Awaitable[Any]], refresh: bool = False
    ) -> Any:
        now = time.monotonic()
        if not refresh:
            hit = self._entries.get(key)
            if hit and hit[0] > now:
                return hit[1]
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            hit = self._entries.get(key)
            if not refresh and hit and hit[0] > time.monotonic():
                return hit[1]
            value = await factory()
            self._entries[key] = (time.monotonic() + self.ttl, value)
            return value

    def clear(self) -> None:
        self._entries.clear()

    def stats(self) -> dict[str, Any]:
        now = time.monotonic()
        return {
            "entries": len(self._entries),
            "live": sum(1 for expiry, _ in self._entries.values() if expiry > now),
            "ttl_seconds": self.ttl,
        }


cache = TTLCache()
_client: AtlassianClient | None = None


def get_client() -> AtlassianClient:
    global _client
    if _client is None:
        try:
            _client = AtlassianClient(get_settings())
        except ConfigError as exc:
            raise HTTPException(status_code=500, detail=f"Configuration: {exc}") from exc
    return _client


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


app = FastAPI(
    title="Jira/Confluence Team Lead API",
    version="0.2.0",
    lifespan=lifespan,
)

# The Angular dev server runs on a different origin. The API is expected to
# be bound to localhost only; do not widen this for a deployed setup without
# putting real auth in front of it first.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:4200",
        "http://127.0.0.1:4200",
    ],
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


def _strip_storage(report: dict[str, Any]) -> dict[str, Any]:
    """Drop the Confluence XHTML blob — the browser never needs it."""
    report.pop("confluence", None)
    return report


async def _guarded(factory: Callable[[], Awaitable[Any]]) -> Any:
    try:
        return await factory()
    except AtlassianError as exc:
        status = exc.status if 400 <= exc.status < 600 else 502
        raise HTTPException(status_code=status, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _csv_ints(raw: str | None) -> list[int]:
    if not raw:
        return []
    out = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            out.append(int(part))
        except ValueError as exc:
            raise HTTPException(
                status_code=400, detail=f"not an integer: {part!r}"
            ) from exc
    return out


def _csv(raw: str | None) -> list[str] | None:
    if not raw:
        return None
    values = [part.strip() for part in raw.split(",") if part.strip()]
    return values or None


# --------------------------------------------------------------------------
# Meta
# --------------------------------------------------------------------------


@app.get("/api/health")
async def health() -> dict[str, Any]:
    client = get_client()
    settings = client.settings
    result: dict[str, Any] = {
        "jira_base_url": settings.jira_base_url,
        "confluence_base_url": settings.confluence_base_url,
        "deployment": settings.deployment,
        "defaults": {
            "project_key": settings.default_project_key,
            "board_id": settings.default_board_id,
            "space_key": settings.default_space_key,
        },
        "dor_labels": list(settings.dor_labels),
        "dod_labels": list(settings.dod_labels),
        "cache": cache.stats(),
    }
    try:
        me = await client.myself()
        result["ok"] = True
        result["user"] = me.get("displayName")
        result["story_points_field"] = await client.story_points_field()
    except AtlassianError as exc:
        result["ok"] = False
        result["error"] = str(exc)
    return result


@app.post("/api/cache/clear")
async def clear_cache() -> dict[str, Any]:
    cache.clear()
    return {"cleared": True}


# --------------------------------------------------------------------------
# Discovery
# --------------------------------------------------------------------------


@app.get("/api/boards")
async def boards(
    project_key: str | None = None, refresh: bool = False
) -> list[dict[str, Any]]:
    client = get_client()
    key = project_key or client.settings.default_project_key

    async def load() -> list[dict[str, Any]]:
        found = await client.list_boards(key)
        return [
            {"id": b.get("id"), "name": b.get("name"), "type": b.get("type")}
            for b in found
        ]

    return await _guarded(lambda: cache.get_or_set(f"boards:{key}", load, refresh))


@app.get("/api/sprints")
async def sprints(
    board_id: int | None = None,
    state: str = "active,closed,future",
    limit: Annotated[int, Query(ge=1, le=200)] = 30,
    refresh: bool = False,
) -> list[dict[str, Any]]:
    client = get_client()
    board = board_id or client.settings.default_board_id
    if board is None:
        raise HTTPException(
            status_code=400,
            detail="No board_id given and JIRA_BOARD_ID is not set.",
        )

    async def load() -> list[dict[str, Any]]:
        found = await client.list_board_sprints(board, state=state)
        found.sort(
            key=lambda s: (s.get("startDate") or "", s.get("id") or 0), reverse=True
        )
        return [reports.sprint_summary(s) for s in found[:limit]]

    return await _guarded(
        lambda: cache.get_or_set(f"sprints:{board}:{state}:{limit}", load, refresh)
    )


# --------------------------------------------------------------------------
# Reports
# --------------------------------------------------------------------------


@app.get("/api/sprints/{sprint_id}/health")
async def sprint_health(sprint_id: int, refresh: bool = False) -> dict[str, Any]:
    client = get_client()

    async def load() -> dict[str, Any]:
        return _strip_storage(await dashboard.sprint_health(client, sprint_id))

    return await _guarded(lambda: cache.get_or_set(f"health:{sprint_id}", load, refresh))


@app.get("/api/sprints/{sprint_id}/issues")
async def sprint_issues(
    sprint_id: int,
    statuses: str | None = None,
    status_categories: str | None = None,
    project_key: str | None = None,
    refresh: bool = False,
) -> dict[str, Any]:
    client = get_client()
    key = f"issues:{sprint_id}:{statuses}:{status_categories}:{project_key}"

    async def load() -> dict[str, Any]:
        return _strip_storage(
            await reports.sprint_issues_report(
                client,
                sprint_id,
                statuses=_csv(statuses),
                status_categories=_csv(status_categories),
                project_key=project_key or client.settings.default_project_key,
            )
        )

    return await _guarded(lambda: cache.get_or_set(key, load, refresh))


@app.get("/api/developer-history")
async def developer_history(
    sprint_ids: Annotated[str, Query(description="comma-separated sprint ids")],
    include_unassigned: bool = False,
    include_issue_detail: bool = False,
    refresh: bool = False,
) -> dict[str, Any]:
    ids = _csv_ints(sprint_ids)
    if not ids:
        raise HTTPException(status_code=400, detail="sprint_ids is required")
    if len(ids) > 10:
        raise HTTPException(
            status_code=400, detail="at most 10 sprints — each pulls full changelogs"
        )
    client = get_client()
    key = f"devhist:{','.join(map(str, ids))}:{include_unassigned}:{include_issue_detail}"

    async def load() -> dict[str, Any]:
        return _strip_storage(
            await reports.developer_sprint_history(
                client,
                ids,
                include_unassigned=include_unassigned,
                include_issue_detail=include_issue_detail,
            )
        )

    return await _guarded(lambda: cache.get_or_set(key, load, refresh))


@app.get("/api/refinement")
async def refinement(
    board_id: int | None = None,
    project_key: str | None = None,
    scope: Literal["backlog", "sprint"] = "backlog",
    sprint_id: int | None = None,
    checks: str | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
    refresh: bool = False,
) -> dict[str, Any]:
    client = get_client()
    selected = tuple(_csv(checks) or ("estimate", "dor", "dod"))
    board = board_id if board_id is not None else client.settings.default_board_id
    key = f"refine:{board}:{project_key}:{scope}:{sprint_id}:{','.join(selected)}:{limit}"

    async def load() -> dict[str, Any]:
        return _strip_storage(
            await reports.refinement_readiness_report(
                client,
                board_id=board,
                project_key=project_key or client.settings.default_project_key,
                scope=scope,
                sprint_id=sprint_id,
                checks=selected,
                limit=limit,
            )
        )

    return await _guarded(lambda: cache.get_or_set(key, load, refresh))


@app.get("/api/stale")
async def stale(
    sprint_id: int | None = None,
    project_key: str | None = None,
    quiet_days: Annotated[float, Query(ge=0)] = 1.0,
    only_in_progress: bool = True,
    limit: Annotated[int, Query(ge=1, le=300)] = 100,
    refresh: bool = False,
) -> dict[str, Any]:
    client = get_client()
    key = f"stale:{sprint_id}:{project_key}:{quiet_days}:{only_in_progress}:{limit}"

    async def load() -> dict[str, Any]:
        return _strip_storage(
            await dashboard.stale_issues_report(
                client,
                sprint_id=sprint_id,
                project_key=project_key
                or (None if sprint_id else client.settings.default_project_key),
                quiet_days=quiet_days,
                only_in_progress=only_in_progress,
                limit=limit,
            )
        )

    return await _guarded(lambda: cache.get_or_set(key, load, refresh))


# --------------------------------------------------------------------------
# Publishing
# --------------------------------------------------------------------------


class PublishRequest(BaseModel):
    """Ask the server to re-run a report and publish it.

    Note this takes a report *kind*, not a body of markup. Accepting raw
    storage-format XHTML from the browser would let anything that can reach
    the API write arbitrary markup into Confluence, so the server always
    regenerates the content itself.
    """

    kind: Literal["sprint_health", "sprint_issues", "developer_history", "refinement", "stale"]
    sprint_id: int | None = None
    sprint_ids: list[int] | None = None
    board_id: int | None = None
    project_key: str | None = None
    scope: Literal["backlog", "sprint"] = "backlog"
    checks: list[str] | None = None
    statuses: list[str] | None = None
    quiet_days: float = 1.0
    table_style: Literal["plain", "table-filter"] = "plain"
    title: str | None = None
    space_key: str | None = None
    parent_page_id: str | None = None


@app.post("/api/publish")
async def publish(request: PublishRequest) -> dict[str, Any]:
    client = get_client()
    style = request.table_style

    async def build() -> tuple[dict[str, Any], str]:
        if request.kind == "sprint_health":
            _require(request.sprint_id is not None, "sprint_id is required")
            report = await dashboard.sprint_health(
                client, request.sprint_id, table_style=style
            )
            return report, f"Sprint health — {report['sprint']['name']}"
        if request.kind == "sprint_issues":
            _require(request.sprint_id is not None, "sprint_id is required")
            report = await reports.sprint_issues_report(
                client,
                request.sprint_id,
                statuses=request.statuses,
                project_key=request.project_key or client.settings.default_project_key,
                table_style=style,
            )
            return report, f"Sprint issues — {report['sprint']['name']}"
        if request.kind == "developer_history":
            _require(bool(request.sprint_ids), "sprint_ids is required")
            report = await reports.developer_sprint_history(
                client, request.sprint_ids, table_style=style
            )
            names = ", ".join(str(s["name"]) for s in report["sprints"])
            return report, f"Developer sprint history — {names}"
        if request.kind == "refinement":
            report = await reports.refinement_readiness_report(
                client,
                board_id=request.board_id
                if request.board_id is not None
                else client.settings.default_board_id,
                project_key=request.project_key or client.settings.default_project_key,
                scope=request.scope,
                sprint_id=request.sprint_id,
                checks=tuple(request.checks or ("estimate", "dor", "dod")),
                table_style=style,
            )
            return report, f"Refinement readiness — {report['scope']}"
        report = await dashboard.stale_issues_report(
            client,
            sprint_id=request.sprint_id,
            project_key=request.project_key
            or (None if request.sprint_id else client.settings.default_project_key),
            quiet_days=request.quiet_days,
            table_style=style,
        )
        return report, f"Quiet work — {report['scope']}"

    async def run() -> dict[str, Any]:
        report, default_title = await build()
        space = request.space_key or client.settings.default_space_key
        if not space:
            raise ValueError(
                "No Confluence space: send space_key or set CONFLUENCE_SPACE_KEY."
            )
        page = await client.upsert_page(
            space,
            request.title or default_title,
            report["confluence"],
            request.parent_page_id or client.settings.default_parent_page_id,
        )
        return {
            "action": page.get("_action"),
            "id": page.get("id"),
            "title": page.get("title"),
            "url": page.get("_url"),
            "space": space,
        }

    return await _guarded(run)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def main(argv: list[str] | None = None) -> None:
    import uvicorn

    parser = argparse.ArgumentParser(description="Dashboard HTTP API")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--reload", action="store_true")
    parser.add_argument("--log-level", default="info")
    args = parser.parse_args(argv)

    uvicorn.run(
        "jira_confluence_mcp.api:app" if args.reload else app,
        host=args.host,
        port=args.port,
        reload=args.reload,
        log_level=args.log_level,
    )


if __name__ == "__main__":
    main()
