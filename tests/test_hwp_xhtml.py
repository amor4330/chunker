"""Parser-level tests for the HWP path (synthetic hwp5html-style XHTML).

The real hwp5html transform is slow and needs a sample file; these exercise the
XHTML -> IR -> Markdown logic directly.
"""

from chunker.hwp_md import xhtml_to_markdown


def _md(body: str) -> str:
    return xhtml_to_markdown(f"<html><body>{body}</body></html>".encode()).markdown


def test_inline_runs_stay_on_one_line() -> None:
    # hwp5html splits an acronym into its own <span> run; it must not break lines.
    body = '<div class="Section"><p><span>전기안전 </span><span>AI</span><span> 플랫폼</span></p></div>'

    assert _md(body) == "전기안전 AI 플랫폼"


def test_tables_stay_interleaved_with_paragraphs() -> None:
    body = (
        '<div class="Section">'
        "<p>앞 문단</p>"
        "<table><tr><td>a</td><td>b</td></tr><tr><td>c</td><td>d</td></tr></table>"
        "<p>뒤 문단</p>"
        "</div>"
    )

    # Two blank lines follow a table per the serialization policy.
    assert _md(body) == "앞 문단\n\n| a | b |\n| --- | --- |\n| c | d |\n\n\n뒤 문단"


def test_merged_cell_with_line_break_becomes_html_br() -> None:
    body = (
        "<table>"
        '<tr><th rowspan="3">담당</th><th>부서</th><th>성명</th></tr>'
        '<tr><td rowspan="2">디지털정보처<br/>AI데이터부</td><td>김용진</td></tr>'
        "</table>"
    )

    out = _md(body)
    assert '<th rowspan="3">담당</th>' in out
    assert '<td rowspan="2">디지털정보처<br>AI데이터부</td>' in out


def test_image_reference_uses_basename() -> None:
    body = '<div><p>그림</p><p><img src="bindata/BIN0003.bmp"/></p></div>'

    assert _md(body) == "그림\n\n![image](BIN0003.bmp)"
