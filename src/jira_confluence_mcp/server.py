"""MCP server exposing the team-lead reporting tools.

Run with ``python -m jira_confluence_mcp.server`` (stdio transport).
"""

from __future__ import annotations

import argparse
import logging
import sys
from typing import Any, Sequence

from mcp.server import MCPServer

from .atlassian import AtlassianClient, AtlassianError
from .config import ConfigError, Settings, get_settings
from . import dashboard, reports

log = logging.getLogger("jira_confluence_mcp")

INSTRUCTIONS = """\
Reporting tools over a Jira/Confluence instance for sprint health, developer
activity and backlog refinement readiness.

Typical flow:
  1. check_connection            – confirm auth and see resolved defaults
  2. list_sprints                – find the sprint ids you need
  3. get_sprint_issues           – what is in a sprint, filtered by status
  4. get_developer_sprint_history– 2-5 sprint rollup per developer
  5. get_refinement_readiness_report – weekly product-facing readiness list

Every report returns `markdown` for reading and can publish itself to
Confluence with publish=true, or hand its `confluence` storage body to
publish_confluence_page.
"""

server: MCPServer = MCPServer(
    name="jira-confluence-mcp",
    version="0.1.0",
    instructions=INSTRUCTIONS,
)

_client: AtlassianClient | None = None


def _settings() -> Settings:
    try:
        return get_settings()
    except ConfigError as exc:
        raise ValueError(f"Configuration problem: {exc}") from exc


def _get_client() -> AtlassianClient:
    global _client
    if _client is None:
        _client = AtlassianClient(_settings())
    return _client


async def _publish(
    report: dict[str, Any],
    *,
    title: str,
    space_key: str | None,
    parent_id: str | None,
) -> dict[str, Any]:
    client = _get_client()
    space = space_key or client.settings.default_space_key
    if not space:
        raise ValueError(
            "No Confluence space: pass space_key or set CONFLUENCE_SPACE_KEY."
        )
    page = await client.upsert_page(
        space,
        title,
        report["confluence"],
        parent_id or client.settings.default_parent_page_id,
    )
    return {
        "action": page.get("_action"),
        "id": page.get("id"),
        "title": page.get("title"),
        "url": page.get("_url"),
        "space": space,
    }


def _finalize(
    report: dict[str, Any], include_confluence_storage: bool
) -> dict[str, Any]:
    if not include_confluence_storage:
        report.pop("confluence", None)
    return report


# --------------------------------------------------------------------------
# Connection / discovery
# --------------------------------------------------------------------------


@server.tool(
    description=(
        "Verify Jira and Confluence credentials and show the resolved "
        "configuration (base URLs, deployment flavour, discovered story "
        "points field, defaults). Run this first on a new instance."
    )
)
async def check_connection() -> dict[str, Any]:
    client = _get_client()
    settings = client.settings
    result: dict[str, Any] = {
        "jira_base_url": settings.jira_base_url,
        "confluence_base_url": settings.confluence_base_url,
        "deployment": settings.deployment,
        "jira_api_version": settings.jira_api_version,
        "defaults": {
            "project_key": settings.default_project_key,
            "board_id": settings.default_board_id,
            "space_key": settings.default_space_key,
            "parent_page_id": settings.default_parent_page_id,
        },
        "refinement": {
            "dor_labels": list(settings.dor_labels),
            "dod_labels": list(settings.dod_labels),
            "issue_types": list(settings.refinement_issue_types),
        },
    }
    try:
        me = await client.myself()
        result["jira"] = {
            "ok": True,
            "user": me.get("displayName"),
            "account": me.get("accountId") or me.get("name"),
        }
        result["story_points_field"] = await client.story_points_field()
    except AtlassianError as exc:
        result["jira"] = {"ok": False, "error": str(exc)}

    if settings.default_space_key:
        try:
            space = await client.confluence_space(settings.default_space_key)
            result["confluence"] = (
                {"ok": True, "space": space.get("name")}
                if space
                else {"ok": False, "error": f"space {settings.default_space_key} not found"}
            )
        except AtlassianError as exc:
            result["confluence"] = {"ok": False, "error": str(exc)}
    else:
        result["confluence"] = {"ok": None, "note": "CONFLUENCE_SPACE_KEY not set"}
    return result


@server.tool(
    description=(
        "List sprints on a board so you can pick sprint ids. state is one of "
        "active, closed, future (comma-separate for several)."
    )
)
async def list_sprints(
    board_id: int | None = None,
    state: str | None = "active,closed",
    limit: int = 20,
) -> dict[str, Any]:
    client = _get_client()
    board = board_id or client.settings.default_board_id
    if board is None:
        boards = await client.list_boards(client.settings.default_project_key)
        return {
            "error": "No board_id given and JIRA_BOARD_ID is not set.",
            "available_boards": [
                {"id": b.get("id"), "name": b.get("name"), "type": b.get("type")}
                for b in boards[:50]
            ],
        }
    sprints = await client.list_board_sprints(board, state=state)
    sprints.sort(key=lambda s: (s.get("startDate") or "", s.get("id") or 0), reverse=True)
    return {
        "board_id": board,
        "count": len(sprints),
        "sprints": [reports.sprint_summary(s) for s in sprints[:limit]],
    }


# --------------------------------------------------------------------------
# 1. Sprint issues
# --------------------------------------------------------------------------


@server.tool(
    description=(
        "Issues in a sprint, optionally filtered by status name (e.g. "
        "'Needs Refinement') or status category (new/indeterminate/done). "
        "Returns key, summary, assignee, story points and status. Set "
        "publish=true to write the result to Confluence."
    )
)
async def get_sprint_issues(
    sprint_id: int,
    statuses: list[str] | None = None,
    status_categories: list[str] | None = None,
    project_key: str | None = None,
    table_style: str = "plain",
    publish: bool = False,
    page_title: str | None = None,
    space_key: str | None = None,
    parent_page_id: str | None = None,
    include_confluence_storage: bool = False,
) -> dict[str, Any]:
    client = _get_client()
    report = await reports.sprint_issues_report(
        client,
        sprint_id,
        statuses=statuses,
        status_categories=status_categories,
        project_key=project_key or client.settings.default_project_key,
        table_style=table_style,
    )
    if publish:
        title = page_title or f"Sprint issues — {report['sprint']['name']}"
        report["page"] = await _publish(
            report, title=title, space_key=space_key, parent_id=parent_page_id
        )
    return _finalize(report, include_confluence_storage)


# --------------------------------------------------------------------------
# 2. Developer sprint history
# --------------------------------------------------------------------------


@server.tool(
    description=(
        "Multi-sprint rollup grouped by developer (2-5 sprints is the useful "
        "range). Uses the Jira changelog, so time-in-status, cycle time and "
        "lead time are real, not inferred from current status. One flat table "
        "with developer as a column, so it can be sorted and filtered."
    )
)
async def get_developer_sprint_history(
    sprint_ids: list[int],
    include_unassigned: bool = False,
    include_issue_detail: bool = False,
    table_style: str = "plain",
    publish: bool = False,
    page_title: str | None = None,
    space_key: str | None = None,
    parent_page_id: str | None = None,
    include_confluence_storage: bool = False,
) -> dict[str, Any]:
    if not sprint_ids:
        raise ValueError("sprint_ids must contain at least one sprint id")
    if len(sprint_ids) > 10:
        raise ValueError(
            "at most 10 sprints per call — each sprint pulls full changelogs"
        )
    client = _get_client()
    report = await reports.developer_sprint_history(
        client,
        sprint_ids,
        include_unassigned=include_unassigned,
        include_issue_detail=include_issue_detail,
        table_style=table_style,
    )
    if publish:
        names = ", ".join(str(s["name"]) for s in report["sprints"])
        report["page"] = await _publish(
            report,
            title=page_title or f"Developer sprint history — {names}",
            space_key=space_key,
            parent_id=parent_page_id,
        )
    return _finalize(report, include_confluence_storage)


# --------------------------------------------------------------------------
# 3. Refinement readiness
# --------------------------------------------------------------------------


@server.tool(
    description=(
        "Weekly refinement readiness report: stories missing an estimate or "
        "missing DOR/DOD labels, plus a suggested attendee list for the "
        "refinement meeting. scope is 'backlog' (board backlog) or 'sprint'. "
        "checks defaults to estimate,dor,dod — add 'description' to also flag "
        "stories with no description."
    )
)
async def get_refinement_readiness_report(
    board_id: int | None = None,
    project_key: str | None = None,
    scope: str = "backlog",
    sprint_id: int | None = None,
    checks: list[str] | None = None,
    issue_types: list[str] | None = None,
    limit: int = 200,
    table_style: str = "plain",
    publish: bool = False,
    page_title: str | None = None,
    space_key: str | None = None,
    parent_page_id: str | None = None,
    include_confluence_storage: bool = False,
) -> dict[str, Any]:
    client = _get_client()
    report = await reports.refinement_readiness_report(
        client,
        board_id=board_id if board_id is not None else client.settings.default_board_id,
        project_key=project_key or client.settings.default_project_key,
        scope=scope,
        sprint_id=sprint_id,
        checks=tuple(checks) if checks else ("estimate", "dor", "dod"),
        issue_types=issue_types,
        limit=limit,
        table_style=table_style,
    )
    if publish:
        report["page"] = await _publish(
            report,
            title=page_title or f"Refinement readiness — {report['scope']}",
            space_key=space_key,
            parent_id=parent_page_id,
        )
    return _finalize(report, include_confluence_storage)


# --------------------------------------------------------------------------
# 4. Sprint health / quiet work (also powers the dashboard)
# --------------------------------------------------------------------------


@server.tool(
    description=(
        "One-call overview of a sprint: totals, completion vs elapsed time, "
        "status and assignee breakdown, and a daily burndown reconstructed "
        "from the changelog. This is what the dashboard overview screen uses."
    )
)
async def get_sprint_health(
    sprint_id: int,
    table_style: str = "plain",
    include_issues: bool = False,
    publish: bool = False,
    page_title: str | None = None,
    space_key: str | None = None,
    parent_page_id: str | None = None,
    include_confluence_storage: bool = False,
) -> dict[str, Any]:
    report = await dashboard.sprint_health(
        _get_client(), sprint_id, table_style=table_style
    )
    if publish:
        report["page"] = await _publish(
            report,
            title=page_title or f"Sprint health — {report['sprint']['name']}",
            space_key=space_key,
            parent_id=parent_page_id,
        )
    if not include_issues:
        report.pop("issues", None)
    return _finalize(report, include_confluence_storage)


@server.tool(
    description=(
        "Work that has gone quiet: active issues with no comment (and no "
        "status change) for more than quiet_days. Because the team logs "
        "daily progress as comments on the story, this surfaces developers "
        "who have stopped posting updates before the weekly review."
    )
)
async def get_stale_issues(
    sprint_id: int | None = None,
    project_key: str | None = None,
    quiet_days: float = 1.0,
    only_in_progress: bool = True,
    limit: int = 100,
    table_style: str = "plain",
    publish: bool = False,
    page_title: str | None = None,
    space_key: str | None = None,
    parent_page_id: str | None = None,
    include_confluence_storage: bool = False,
) -> dict[str, Any]:
    client = _get_client()
    report = await dashboard.stale_issues_report(
        client,
        sprint_id=sprint_id,
        project_key=project_key or (None if sprint_id else client.settings.default_project_key),
        quiet_days=quiet_days,
        only_in_progress=only_in_progress,
        limit=limit,
        table_style=table_style,
    )
    if publish:
        report["page"] = await _publish(
            report,
            title=page_title or f"Quiet work — {report['scope']}",
            space_key=space_key,
            parent_id=parent_page_id,
        )
    return _finalize(report, include_confluence_storage)


# --------------------------------------------------------------------------
# Confluence
# --------------------------------------------------------------------------


@server.tool(
    description=(
        "Create or overwrite a Confluence page. body must be Confluence "
        "storage format (XHTML) — pass the `confluence` value from a report, "
        "or your own markup. Matching an existing page by title updates it."
    )
)
async def publish_confluence_page(
    title: str,
    body: str,
    space_key: str | None = None,
    parent_page_id: str | None = None,
) -> dict[str, Any]:
    return await _publish(
        {"confluence": body},
        title=title,
        space_key=space_key,
        parent_id=parent_page_id,
    )


@server.tool(
    description=(
        "Report what this Confluence instance supports for interactive "
        "tables: deployment flavour and whether the Table Filter, Charts & "
        "Spreadsheet app is installed. Use before choosing table_style."
    )
)
async def check_confluence_capabilities(space_key: str | None = None) -> dict[str, Any]:
    client = _get_client()
    settings = client.settings
    space = space_key or settings.default_space_key
    result: dict[str, Any] = {
        "deployment": settings.deployment,
        "confluence_base_url": settings.confluence_base_url,
        "space": space,
        "table_styles": {
            "plain": "always available; static, not sortable or filterable",
            "table-filter": "needs the Table Filter, Charts & Spreadsheet app",
        },
    }
    apps = await client.installed_apps()
    if apps is None:
        result["table_filter_app"] = {
            "detected": None,
            "note": (
                "Could not read the app inventory (needs Confluence admin "
                "rights). Ask an admin whether 'Table Filter, Charts & "
                "Spreadsheet' is installed and licensed, or publish one test "
                "page with table_style='table-filter' and look at it."
            ),
        }
    else:
        matches = [
            {
                "key": app.get("key"),
                "name": app.get("name"),
                "enabled": app.get("enabled"),
                "version": app.get("version"),
            }
            for app in apps
            if "table" in str(app.get("name", "")).lower()
            and "filter" in str(app.get("name", "")).lower()
        ]
        result["table_filter_app"] = {
            "detected": bool(matches),
            "matches": matches,
        }
    result["recommendation"] = (
        "If the app is unavailable, keep table_style='plain' and re-run the "
        "report with a different sort when another view is needed. Confluence "
        "Cloud's 'database' content type is the other interactive option, but "
        "it cannot be created through the REST content API used here."
    )
    return result


# --------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Jira/Confluence MCP server")
    parser.add_argument(
        "--transport",
        default="stdio",
        choices=["stdio", "sse", "streamable-http"],
    )
    parser.add_argument("--log-level", default="INFO")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=args.log_level.upper(),
        stream=sys.stderr,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    server.run(transport=args.transport)


if __name__ == "__main__":
    main()
