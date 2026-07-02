from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

from chunker.hwpx_md import convert_hwpx_to_markdown

_NS = 'xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph"'


def _cell(text: str, *, col: int, row: int, colspan: int = 1, rowspan: int = 1) -> str:
    return (
        "<hp:tc>"
        f'<hp:cellAddr colAddr="{col}" rowAddr="{row}"/>'
        f'<hp:cellSpan colSpan="{colspan}" rowSpan="{rowspan}"/>'
        f"<hp:subList><hp:p><hp:run><hp:t>{text}</hp:t></hp:run></hp:p></hp:subList>"
        "</hp:tc>"
    )


def _hwpx(section_xml: str) -> bytes:
    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
        archive.writestr("Contents/section0.xml", f'<?xml version="1.0"?>\n<root {_NS}>{section_xml}</root>')
    return buffer.getvalue()


def test_merged_cells_serialize_as_html_table() -> None:
    section = (
        "<hp:p><hp:run><hp:t>Intro</hp:t></hp:run></hp:p>"
        "<hp:p><hp:run><hp:tbl>"
        f"<hp:tr>{_cell('Header', col=0, row=0, colspan=2)}</hp:tr>"
        f"<hp:tr>{_cell('A', col=0, row=1)}{_cell('B', col=1, row=1)}</hp:tr>"
        "</hp:tbl></hp:run></hp:p>"
    )

    markdown = convert_hwpx_to_markdown(_hwpx(section)).markdown

    assert markdown == (
        "Intro\n\n"
        "<table>\n"
        '<tr><th colspan="2">Header</th></tr>\n'
        "<tr><td>A</td><td>B</td></tr>\n"
        "</table>"
    )


def test_simple_table_serializes_as_pipe_table() -> None:
    section = (
        "<hp:p><hp:run><hp:tbl>"
        f"<hp:tr>{_cell('a', col=0, row=0)}{_cell('b', col=1, row=0)}</hp:tr>"
        f"<hp:tr>{_cell('c', col=0, row=1)}{_cell('d', col=1, row=1)}</hp:tr>"
        "</hp:tbl></hp:run></hp:p>"
    )

    markdown = convert_hwpx_to_markdown(_hwpx(section)).markdown

    assert markdown == "| a | b |\n| --- | --- |\n| c | d |"


def test_empty_section_returns_empty_markdown() -> None:
    assert convert_hwpx_to_markdown(_hwpx("")).markdown == ""
