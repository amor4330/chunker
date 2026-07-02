"""HWP (HWP5/OLE) -> Markdown adapter.

Primary path: walk pyhwp's parsed model events (``Hwp5File.events()``) directly
and build the shared IR. This skips the ``hwp5html`` XSLT/XHTML pipeline, which
dominates conversion time (a 2.4 MB file went from ~697s to a few seconds) while
reusing pyhwp's binary record parsing (the correct, hard part). Tables keep
rowspan/colspan, ``ShapePicture`` resolves to a ``BinData`` stream, and output
goes through the same serializer as HWPX.

Fallback: if the event walk raises, fall back to the slower but battle-tested
``hwp5html`` XSLT path (``_render_xhtml`` + ``xhtml_to_markdown``). See SKILL §2.
"""

from __future__ import annotations

import contextlib
import logging
import os
import re
import tempfile
from pathlib import Path

from lxml import etree

from chunker.document import ImageAsset, MarkdownDocument, media_type_for
from chunker.serialize import Block, Cell, Image, Paragraph, Table, serialize_blocks

# Block-level elements that hold one unit of text. Everything else (div, body,
# section, span, ...) is a container we recurse into, so tables stay interleaved
# with the paragraphs around them.
_PARAGRAPH_TAGS = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "li"}
# Tags that end the current text line during collection.
_LINE_BREAK_TAGS = _PARAGRAPH_TAGS | {"div", "br", "tr"}


def convert_hwp_to_markdown(file_bytes: bytes) -> MarkdownDocument:
    logging.getLogger("hwp5").setLevel(logging.ERROR)
    from hwp5.xmlmodel import Hwp5File

    with tempfile.TemporaryDirectory() as tmp:
        hwp_path = os.path.join(tmp, "input.hwp")
        Path(hwp_path).write_bytes(file_bytes)
        try:
            with contextlib.closing(Hwp5File(hwp_path)) as hwp5file:
                return _events_to_document(hwp5file)
        except Exception:
            # Slower but battle-tested fallback (XSLT -> XHTML -> IR).
            return xhtml_to_markdown(_render_xhtml(file_bytes))


# --- primary path: direct event walk --------------------------------------


class _Container:
    """A text sink (document root or one table cell) collecting ordered blocks."""

    def __init__(self) -> None:
        self.blocks: list[Block] = []
        self._line: list[str] = []

    def start_line(self) -> None:
        self._line = []

    def add_text(self, text: str) -> None:
        if text:
            self._line.append(text)

    def flush_line(self) -> None:
        text = "".join(self._line).strip()
        self._line = []
        if text:
            self.blocks.append(Paragraph(text))

    def cell_text(self) -> str:
        return "\n".join(b.text for b in self.blocks if isinstance(b, Paragraph))

    def image_blocks(self) -> list[Image]:
        return [b for b in self.blocks if isinstance(b, Image)]

    def table_blocks(self) -> list[Table]:
        return [b for b in self.blocks if isinstance(b, Table)]


def _events_to_document(hwp5file) -> MarkdownDocument:
    from hwp5.treeop import ENDEVENT, STARTEVENT

    bindata_names = list(hwp5file["BinData"]) if "BinData" in hwp5file else []
    root = _Container()
    stack: list[_Container] = [root]
    tables: list[dict] = []  # partial tables: {"rows": [...], "row": [...]}
    cells: list[tuple[Cell, _Container]] = []

    for event, (model, attributes, _context) in hwp5file.events():
        name = model.__name__
        if name == "Paragraph":
            stack[-1].start_line() if event == STARTEVENT else stack[-1].flush_line()
        elif name == "Text":
            if event == STARTEVENT:
                stack[-1].add_text(attributes.get("text", ""))
        elif name == "ControlChar":
            if event == STARTEVENT and attributes.get("code") == 9:  # tab
                stack[-1].add_text("\t")
        elif name == "TableControl":
            if event == STARTEVENT:
                stack[-1].flush_line()
                tables.append({"rows": [], "row": []})
            elif tables:
                stack[-1].blocks.append(Table(rows=tables.pop()["rows"]))
        elif name == "TableRow":
            if event == ENDEVENT and tables:
                tables[-1]["rows"].append(tables[-1]["row"])
                tables[-1]["row"] = []
        elif name == "TableCell":
            if event == STARTEVENT:
                cell = Cell(
                    col=_int(attributes.get("col")),
                    row=_int(attributes.get("row")),
                    colspan=_int(attributes.get("colspan"), 1),
                    rowspan=_int(attributes.get("rowspan"), 1),
                )
                container = _Container()
                cells.append((cell, container))
                stack.append(container)
            elif cells:
                cell, container = cells.pop()
                stack.pop()
                container.flush_line()
                cell.text = container.cell_text()
                cell.images = container.image_blocks()
                cell.nested_tables = container.table_blocks()
                if tables:
                    tables[-1]["row"].append(cell)
        elif name == "ShapePicture" and event == STARTEVENT:
            src = _bindata_name(bindata_names, (attributes.get("picture") or {}).get("bindata_id"))
            if src:
                stack[-1].flush_line()
                stack[-1].blocks.append(Image(src=src))

    root.flush_line()
    markdown = serialize_blocks(root.blocks)
    images = _hwp_images(root.blocks, hwp5file, bindata_names)
    return MarkdownDocument(markdown=markdown, pages=[markdown], images=images)


def _bindata_name(names: list[str], bindata_id: object) -> str | None:
    if isinstance(bindata_id, int) and 1 <= bindata_id <= len(names):
        return names[bindata_id - 1]
    return None


def _hwp_images(blocks: list[Block], hwp5file, names: list[str]) -> list[ImageAsset]:
    srcs = _collect_image_srcs(blocks)
    if not srcs or "BinData" not in hwp5file:
        return []
    from hwp5.storage import unpack

    assets: list[ImageAsset] = []
    with tempfile.TemporaryDirectory() as bindata_dir:
        unpack(hwp5file["BinData"], bindata_dir)
        for src in srcs:
            path = Path(bindata_dir) / src
            if path.exists():
                assets.append(ImageAsset(src=src, data=path.read_bytes(), media_type=media_type_for(src)))
    return assets


def _collect_image_srcs(blocks: list[Block]) -> list[str]:
    srcs: list[str] = []

    def visit(block: Block) -> None:
        if isinstance(block, Image):
            srcs.append(block.src)
        elif isinstance(block, Table):
            for row in block.rows:
                for cell in row:
                    srcs.extend(image.src for image in cell.images)
                    for nested in cell.nested_tables:
                        visit(nested)

    for block in blocks:
        visit(block)
    return list(dict.fromkeys(srcs))


def _int(value: object, default: int = 0) -> int:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


# --- fallback path: hwp5html XSLT -> XHTML -> IR ---------------------------


def xhtml_to_markdown(xhtml: bytes) -> MarkdownDocument:
    """Parse hwp5html XHTML into shared IR and serialize (testable in isolation)."""

    root = etree.fromstring(xhtml, parser=etree.XMLParser(recover=True))
    if root is None:
        raise ValueError("HWP conversion produced no parseable XHTML.")
    blocks = _html_blocks(root)
    markdown = serialize_blocks(blocks)
    return MarkdownDocument(markdown=markdown, pages=[markdown])


def _render_xhtml(file_bytes: bytes) -> bytes:
    # pyhwp emits verbose debug logs during transform; quiet them.
    logging.getLogger("hwp5").setLevel(logging.ERROR)
    from hwp5.hwp5html import HTMLTransform
    from hwp5.xmlmodel import Hwp5File

    with tempfile.TemporaryDirectory() as tmp:
        hwp_path = os.path.join(tmp, "input.hwp")
        with open(hwp_path, "wb") as handle:
            handle.write(file_bytes)
        outdir = os.path.join(tmp, "out")
        os.makedirs(outdir, exist_ok=True)
        try:
            transform = HTMLTransform()
            with contextlib.closing(Hwp5File(hwp_path)) as hwp5file:
                transform.transform_hwp5_to_dir(hwp5file, outdir)
        except Exception as exc:  # pyhwp raises various format/parse errors
            raise ValueError(f"Failed to convert HWP file: {exc}") from exc

        index = os.path.join(outdir, "index.xhtml")
        if not os.path.exists(index):
            raise ValueError("HWP conversion produced no output.")
        with open(index, "rb") as handle:
            return handle.read()


def _local(tag: object) -> str:
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1].lower()


def _html_blocks(element: etree._Element) -> list[Block]:
    blocks: list[Block] = []
    for child in element:
        tag = _local(child.tag)
        if tag == "table":
            blocks.append(_html_table(child))
        elif tag == "img":
            src = child.get("src")
            if src:
                blocks.append(Image(src=os.path.basename(src)))
        elif tag in _PARAGRAPH_TAGS:
            text = _block_text(child)
            if text:
                blocks.append(Paragraph(text))
            blocks.extend(_images_excluding_tables(child))
            for descendant in child:
                blocks.extend(_tables_under(descendant))
        else:  # div / body / section / ... -> recurse to keep document order
            blocks.extend(_html_blocks(child))
    return blocks


def _tables_under(element: etree._Element) -> list[Block]:
    return [_html_table(node) for node in element.iter() if _local(node.tag) == "table"]


def _html_table(table: etree._Element) -> Table:
    rows: list[list[Cell]] = []
    for tr in _rows_of(table):
        row: list[Cell] = []
        col = 0
        for tc in (c for c in tr if _local(c.tag) in {"td", "th"}):
            rowspan = _to_int(tc.get("rowspan"), 1)
            colspan = _to_int(tc.get("colspan"), 1)
            row.append(
                Cell(
                    text=_block_text(tc),
                    row=len(rows),
                    col=col,
                    rowspan=rowspan,
                    colspan=colspan,
                    images=_images_excluding_tables(tc),
                    nested_tables=[_html_table(n) for n in _direct_child_tables(tc)],
                )
            )
            col += colspan
        if row:
            rows.append(row)
    return Table(rows=rows)


def _direct_child_tables(cell: etree._Element) -> list[etree._Element]:
    """Tables nested in a cell with no intervening table (deeper nesting is
    handled when that nested table is itself parsed)."""

    return [
        node
        for node in cell.iter()
        if _local(node.tag) == "table" and not _has_table_ancestor(node, cell)
    ]


def _rows_of(table: etree._Element) -> list[etree._Element]:
    rows = [c for c in table if _local(c.tag) == "tr"]
    for body in (c for c in table if _local(c.tag) in {"tbody", "thead", "tfoot"}):
        rows.extend(c for c in body if _local(c.tag) == "tr")
    return rows


def _block_text(element: etree._Element) -> str:
    """Text of ``element`` with one line per block, inline runs kept together.

    Inline spans inside a paragraph are concatenated (spaces preserved) so an
    acronym run like ``AI`` does not split onto its own line; block boundaries
    (``<p>``, ``<div>``, ``<br>``, ...) start a new line. Lines are joined with
    ``\\n`` so the serializer can render them as ``<br>`` (HTML cells) or spaces
    (pipe cells). Nested ``<table>`` subtrees are skipped.
    """

    lines: list[str] = []
    buffer: list[str] = []

    def flush() -> None:
        text = re.sub(r"[ \t]+", " ", "".join(buffer)).strip()
        buffer.clear()
        if text:
            lines.append(text)

    def walk(node: etree._Element) -> None:
        tag = _local(node.tag)
        if tag == "table":
            return  # handled separately as its own block
        if tag == "br":
            flush()
            if node.tail:
                buffer.append(node.tail)
            return
        is_block = tag in _LINE_BREAK_TAGS
        if is_block:
            flush()
        if node.text:
            buffer.append(node.text)
        for child in node:
            walk(child)
        if is_block:
            flush()
        if node.tail:
            buffer.append(node.tail)

    walk(element)
    flush()
    return "\n".join(lines)


def _images_excluding_tables(element: etree._Element) -> list[Image]:
    images: list[Image] = []
    for node in element.iter():
        if _local(node.tag) == "img":
            # Skip images that belong to a nested table (handled by that table).
            if _has_table_ancestor(node, element):
                continue
            src = node.get("src")
            if src:
                images.append(Image(src=os.path.basename(src)))
    return images


def _has_table_ancestor(node: etree._Element, stop: etree._Element) -> bool:
    parent = node.getparent()
    while parent is not None and parent is not stop:
        if _local(parent.tag) == "table":
            return True
        parent = parent.getparent()
    return False


def _to_int(value: object, default: int) -> int:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
