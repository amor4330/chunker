from chunker.serialize import Cell, Image, Paragraph, Table, serialize_blocks


def test_simple_table_renders_pipe_table() -> None:
    table = Table(rows=[[Cell("a"), Cell("b")], [Cell("c"), Cell("d")]])

    assert serialize_blocks([table]) == "| a | b |\n| --- | --- |\n| c | d |"


def test_merged_table_renders_html_with_th_and_spans() -> None:
    table = Table(
        rows=[
            [Cell("Head", colspan=2)],
            [Cell("a"), Cell("b")],
        ]
    )

    assert serialize_blocks([table]) == (
        "<table>\n"
        '<tr><th colspan="2">Head</th></tr>\n'
        "<tr><td>a</td><td>b</td></tr>\n"
        "</table>"
    )


def test_rowspan_only_omits_colspan_one() -> None:
    table = Table(rows=[[Cell("x", rowspan=2), Cell("y")], [Cell("z")]])

    html = serialize_blocks([table])
    assert '<th rowspan="2">x</th>' in html
    assert "colspan" not in html


def test_cell_line_breaks_become_br_in_html() -> None:
    table = Table(rows=[[Cell("line1\nline2", colspan=2)], [Cell("a"), Cell("b")]])

    assert "line1<br>line2" in serialize_blocks([table])


def test_image_block_and_trailing_blank_lines_after_table() -> None:
    table = Table(rows=[[Cell("a"), Cell("b")]])
    out = serialize_blocks([table, Paragraph("after")])

    # Two blank lines between the table and the following paragraph.
    assert out.endswith("| --- | --- |\n\n\nafter")
    assert serialize_blocks([Image("image_001.bmp")]) == "![image](image_001.bmp)"


def test_nested_table_forces_html_embed() -> None:
    inner = Table(rows=[[Cell("n1"), Cell("n2")]])
    outer = Table(rows=[[Cell("a", nested_tables=[inner]), Cell("b")]])

    out = serialize_blocks([outer])
    assert out.startswith("<table>")
    assert "<table>\n<tr><th>n1</th><th>n2</th></tr>\n</table>" in out
