from __future__ import annotations

from jira_confluence_mcp import render


def test_markdown_table_escapes_pipes_and_renders_none_as_dash():
    table = render.markdown_table(
        ["Key", "Summary", "Points"], [["A-1", "a | b", None]]
    )
    assert "| A-1 | a \\| b | — |" in table


def test_confluence_table_escapes_markup():
    table = render.confluence_table(["Summary"], [["<script>x & y</script>"]])
    assert "&lt;script&gt;x &amp; y&lt;/script&gt;" in table
    assert "<script>" not in table


def test_confluence_table_links_a_column():
    table = render.confluence_table(
        ["Key", "Summary"],
        [["A-1", "work"]],
        links={0: "https://jira/browse/{value}"},
    )
    assert '<a href="https://jira/browse/A-1">A-1</a>' in table


def test_table_filter_style_wraps_the_table():
    plain = render.styled_table(["A"], [[1]], style="plain")
    filtered = render.styled_table(
        ["A"], [[1]], style="table-filter", default_column="A"
    )
    assert plain.startswith("<table>")
    assert 'ac:name="table-filter"' in filtered
    assert "<table>" in filtered
    assert '<ac:parameter ac:name="default">A</ac:parameter>' in filtered


def test_page_body_has_title_and_footer():
    body = render.page_body("Report", [render.paragraph("hi")], intro="context")
    assert body.startswith("<h1>Report</h1>")
    assert 'ac:name="info"' in body
    assert "jira-confluence-mcp" in body


def test_bullet_list_handles_empty():
    assert render.bullet_list([]) == "<p>—</p>"
    assert render.bullet_list(["a", "b"]) == "<ul><li>a</li><li>b</li></ul>"
