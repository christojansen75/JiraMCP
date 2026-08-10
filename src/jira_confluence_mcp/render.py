"""Rendering of report rows to Markdown and Confluence storage format.

Confluence storage format is XHTML. Plain ``<table>`` markup is *not*
sortable or filterable when rendered, so ``table_style="table-filter"``
wraps the table in the Table Filter, Charts & Spreadsheet macro when that
app is available on the target instance. ``table_style="plain"`` is the
always-works fallback.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterable, Sequence

TableStyle = str  # "plain" | "table-filter"


def esc(value: Any) -> str:
    """XML-escape a cell value; None renders as an em dash."""
    if value is None:
        return "—"
    text = str(value)
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _md_cell(value: Any) -> str:
    if value is None:
        return "—"
    return str(value).replace("|", "\\|").replace("\n", " ")


def markdown_table(headers: Sequence[str], rows: Iterable[Sequence[Any]]) -> str:
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in rows:
        lines.append("| " + " | ".join(_md_cell(cell) for cell in row) + " |")
    return "\n".join(lines)


def confluence_table(
    headers: Sequence[str],
    rows: Iterable[Sequence[Any]],
    *,
    links: dict[int, str] | None = None,
) -> str:
    """Storage-format table. ``links`` maps column index -> URL template
    using ``{value}`` and the row's other cells by index, e.g. ``{0}``."""
    head = "".join(f"<th>{esc(h)}</th>" for h in headers)
    body_rows = []
    for row in rows:
        cells = []
        for index, cell in enumerate(row):
            if links and index in links and cell is not None:
                href = links[index].format(*[str(c) for c in row], value=cell)
                cells.append(f'<td><a href="{esc(href)}">{esc(cell)}</a></td>')
            else:
                cells.append(f"<td>{esc(cell)}</td>")
        body_rows.append("<tr>" + "".join(cells) + "</tr>")
    return (
        "<table><thead><tr>"
        + head
        + "</tr></thead><tbody>"
        + "".join(body_rows)
        + "</tbody></table>"
    )


def wrap_table_filter(table_xhtml: str, *, default_column: str | None = None) -> str:
    """Wrap a table in the Table Filter macro (Stiltsoft app).

    Silently degrades on instances without the app: Confluence renders an
    "unknown macro" placeholder above an otherwise-intact table, so no data
    is lost — but prefer checking availability first with
    ``check_confluence_capabilities``.
    """
    params = [
        '<ac:parameter ac:name="hidden">false</ac:parameter>',
        '<ac:parameter ac:name="limitHeight">false</ac:parameter>',
        '<ac:parameter ac:name="totalRow">false</ac:parameter>',
    ]
    if default_column:
        params.append(
            f'<ac:parameter ac:name="default">{esc(default_column)}</ac:parameter>'
        )
    return (
        '<ac:structured-macro ac:name="table-filter" ac:schema-version="1">'
        + "".join(params)
        + "<ac:rich-text-body>"
        + table_xhtml
        + "</ac:rich-text-body></ac:structured-macro>"
    )


def styled_table(
    headers: Sequence[str],
    rows: Iterable[Sequence[Any]],
    *,
    style: TableStyle = "plain",
    links: dict[int, str] | None = None,
    default_column: str | None = None,
) -> str:
    table = confluence_table(headers, rows, links=links)
    if style == "table-filter":
        return wrap_table_filter(table, default_column=default_column)
    return table


def heading(level: int, text: str) -> str:
    return f"<h{level}>{esc(text)}</h{level}>"


def paragraph(text: str) -> str:
    return f"<p>{esc(text)}</p>"


def info_panel(text: str) -> str:
    return (
        '<ac:structured-macro ac:name="info" ac:schema-version="1">'
        f"<ac:rich-text-body><p>{esc(text)}</p></ac:rich-text-body>"
        "</ac:structured-macro>"
    )


def bullet_list(items: Iterable[Any]) -> str:
    entries = "".join(f"<li>{esc(item)}</li>" for item in items)
    return f"<ul>{entries}</ul>" if entries else "<p>—</p>"


def generated_footer(source: str) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    return (
        "<hr/><p><em>"
        + esc(f"Generated {stamp} by jira-confluence-mcp ({source}). ")
        + esc("Re-running the report overwrites this page.")
        + "</em></p>"
    )


def page_body(
    title: str,
    sections: Iterable[str],
    *,
    intro: str | None = None,
    source: str = "report",
) -> str:
    parts = [heading(1, title)]
    if intro:
        parts.append(info_panel(intro))
    parts.extend(sections)
    parts.append(generated_footer(source))
    return "".join(parts)
