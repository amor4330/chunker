"""Shared intermediate representation (IR) and the single Markdown serializer.

Every format adapter (HWPX / HWP / PDF) converts its source into the same IR
blocks defined here, then calls :func:`serialize_blocks`. Serialization policy
lives only in this module so all formats produce consistent Markdown.

Policy (see SKILL ``doc2md-chunker`` §3):
- A table with no merged cells -> GFM pipe table.
- A table with any ``rowspan > 1`` / ``colspan > 1`` (or nested tables)
  -> HTML ``<table>``; ``rowspan="1"`` / ``colspan="1"`` are omitted; the first
  row uses ``<th>`` and later rows use ``<td>``; cell line breaks become ``<br>``.
- Images render as ``![image](src)``.
- Two blank lines follow every table.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Image:
    """An image reference (``![image](src)``)."""

    src: str


@dataclass
class Cell:
    """A single table cell in the shared IR."""

    text: str = ""
    row: int = 0
    col: int = 0
    rowspan: int = 1
    colspan: int = 1
    images: list[Image] = field(default_factory=list)
    nested_tables: list["Table"] = field(default_factory=list)

    @property
    def is_merged(self) -> bool:
        return self.rowspan > 1 or self.colspan > 1


@dataclass
class Table:
    """A table as a list of rows, each row a list of :class:`Cell`."""

    rows: list[list[Cell]] = field(default_factory=list)

    @property
    def has_span(self) -> bool:
        return any(cell.is_merged for row in self.rows for cell in row)

    @property
    def has_nested(self) -> bool:
        return any(cell.nested_tables for row in self.rows for cell in row)


@dataclass
class Paragraph:
    """A block of text."""

    text: str


Block = Paragraph | Table | Image


def serialize_blocks(blocks: list[Block]) -> str:
    """Render IR blocks to a single Markdown string."""

    parts: list[str] = []
    for block in blocks:
        if isinstance(block, Paragraph):
            text = block.text.strip("\n")
            if text:
                parts.append(text)
        elif isinstance(block, Image):
            parts.append(_image_markdown(block))
        elif isinstance(block, Table):
            parts.append(serialize_table(block))
        else:  # pragma: no cover - defensive
            raise TypeError(f"Unsupported block type: {type(block)!r}")

    return "\n\n".join(part for part in parts if part).strip()


def serialize_table(table: Table) -> str:
    """Serialize a table per policy and append two trailing blank lines."""

    if not table.rows:
        return ""
    body = _html_table(table) if (table.has_span or table.has_nested) else _pipe_table(table)
    # Two blank lines after the table (the join in serialize_blocks adds one
    # separating blank line, so a trailing newline yields the second).
    return f"{body}\n"


def _image_markdown(image: Image) -> str:
    return f"![image]({image.src})"


def _column_count(table: Table) -> int:
    return max((sum(cell.colspan for cell in row) for row in table.rows), default=0)


def _cell_inline(cell: Cell, *, line_break: str) -> str:
    """Inline cell content: text + images + nested tables, joined for one cell."""

    pieces: list[str] = []
    text = cell.text.strip("\n")
    if text:
        pieces.append(text.replace("\n", line_break))
    pieces.extend(_image_markdown(image) for image in cell.images)
    # A nested table can only live inside an HTML cell (its presence forces the
    # parent to HTML), so always embed it as HTML rather than a pipe table.
    pieces.extend(_html_table(nested) for nested in cell.nested_tables)
    return line_break.join(piece for piece in pieces if piece)


def _html_table(table: Table) -> str:
    lines = ["<table>"]
    for row_index, row in enumerate(table.rows):
        tag = "th" if row_index == 0 else "td"
        cells: list[str] = []
        for cell in row:
            attr = ""
            if cell.rowspan > 1:
                attr += f' rowspan="{cell.rowspan}"'
            if cell.colspan > 1:
                attr += f' colspan="{cell.colspan}"'
            content = _cell_inline(cell, line_break="<br>")
            cells.append(f"<{tag}{attr}>{content}</{tag}>")
        lines.append("<tr>" + "".join(cells) + "</tr>")
    lines.append("</table>")
    return "\n".join(lines)


def _pipe_table(table: Table) -> str:
    width = _column_count(table)
    if width == 0:
        return ""

    def render_row(row: list[Cell]) -> str:
        values = [_cell_inline(cell, line_break=" ") for cell in row]
        values += [""] * (width - len(values))
        return "| " + " | ".join(values) + " |"

    lines = [render_row(table.rows[0])]
    lines.append("| " + " | ".join(["---"] * width) + " |")
    lines.extend(render_row(row) for row in table.rows[1:])
    return "\n".join(lines)
