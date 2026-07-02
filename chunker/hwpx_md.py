"""HWPX -> Markdown adapter.

HWPX is a ZIP of XML. We read ``Contents/section*.xml`` in order and walk the
tree with namespace-agnostic (local-name) matching, building shared-IR blocks
(:mod:`chunker.serialize`). Tables keep their ``cellSpan`` (colSpan/rowSpan) and
``cellAddr`` so merged cells survive into the serializer, which decides pipe vs.
HTML. ``python-hwpx``'s ``export_markdown`` is intentionally avoided because it
drops merged-cell metadata.
"""

from __future__ import annotations

import zipfile
from io import BytesIO

from lxml import etree

from chunker.document import ImageAsset, MarkdownDocument, media_type_for
from chunker.serialize import Block, Cell, Image, Paragraph, Table, serialize_blocks


def convert_hwpx_to_markdown(file_bytes: bytes) -> MarkdownDocument:
    try:
        with zipfile.ZipFile(BytesIO(file_bytes)) as archive:
            section_names = sorted(
                name
                for name in archive.namelist()
                if name.startswith("Contents/section") and name.endswith(".xml")
            )
            if not section_names:
                raise ValueError("HWPX section XML files were not found.")
            bin_data = _binary_item_map(archive)
            blocks: list[Block] = []
            for name in section_names:
                root = etree.fromstring(archive.read(name))
                blocks.extend(_blocks_in_order(root, bin_data))
            images = _extract_images(blocks, archive)
    except zipfile.BadZipFile as exc:
        raise ValueError("Invalid HWPX file.") from exc
    except etree.XMLSyntaxError as exc:
        raise ValueError("Invalid HWPX XML content.") from exc

    markdown = serialize_blocks(blocks)
    return MarkdownDocument(markdown=markdown, pages=[markdown], images=images)


def _extract_images(blocks: list[Block], archive: zipfile.ZipFile) -> list[ImageAsset]:
    """Read referenced BinData bytes for the image ``src`` values in the blocks."""

    names = set(archive.namelist())
    assets: list[ImageAsset] = []
    for src in _collect_image_srcs(blocks):
        if src in names:
            assets.append(ImageAsset(src=src, data=archive.read(src), media_type=media_type_for(src)))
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


def _local(tag: object) -> str:
    if not isinstance(tag, str):  # comments / processing instructions
        return ""
    return tag.rsplit("}", 1)[-1]


def _binary_item_map(archive: zipfile.ZipFile) -> dict[str, str]:
    """Map ``binaryItemIDRef`` -> a ``BinData/...`` filename when discoverable."""

    bin_files = [name for name in archive.namelist() if name.startswith("BinData/")]
    mapping: dict[str, str] = {}
    for name in bin_files:
        # BinData/image1.png -> id "image1"
        stem = name.split("/", 1)[1].rsplit(".", 1)[0]
        mapping[stem] = name
    return mapping


def _blocks_in_order(element: etree._Element, bin_data: dict[str, str]) -> list[Block]:
    """Yield Paragraph/Table/Image blocks in document order.

    Tables are emitted whole (their cells are not re-visited as paragraphs);
    paragraph text excludes anything nested inside a deeper table.
    """

    blocks: list[Block] = []
    for child in element:
        tag = _local(child.tag)
        if tag == "tbl":
            blocks.append(_parse_table(child, bin_data))
        elif tag == "p":
            text = _paragraph_text(child)
            if text:
                blocks.append(Paragraph(text))
            for image in _paragraph_images(child, bin_data):
                blocks.append(image)
            # Tables nested inside this paragraph, kept in order.
            for nested in child:
                blocks.extend(_tables_under(nested, bin_data))
        else:
            blocks.extend(_blocks_in_order(child, bin_data))
    return blocks


def _tables_under(element: etree._Element, bin_data: dict[str, str]) -> list[Block]:
    blocks: list[Block] = []
    for descendant in element.iter():
        if _local(descendant.tag) == "tbl":
            blocks.append(_parse_table(descendant, bin_data))
    return blocks


def _nearest_ancestor_is(node: etree._Element, ancestor: etree._Element, stop_tag: str) -> bool:
    """True if ``node``'s closest ``stop_tag`` ancestor is ``ancestor`` itself."""

    parent = node.getparent()
    while parent is not None:
        if _local(parent.tag) == stop_tag:
            return parent is ancestor
        parent = parent.getparent()
    return False


def _paragraph_text(paragraph: etree._Element) -> str:
    """Collect ``<t>`` text belonging to this paragraph (not to a nested table)."""

    parts: list[str] = []
    for t_node in paragraph.iter():
        if _local(t_node.tag) != "t":
            continue
        if not _nearest_ancestor_is(t_node, paragraph, "p"):
            continue
        text = "".join(t_node.itertext())
        if text:
            parts.append(text)
    return "".join(parts).strip()


def _paragraph_images(paragraph: etree._Element, bin_data: dict[str, str]) -> list[Image]:
    images: list[Image] = []
    for node in paragraph.iter():
        ref = node.get("binaryItemIDRef")
        if ref and _nearest_ancestor_is(node, paragraph, "p"):
            images.append(Image(src=bin_data.get(ref, ref)))
    return images


def _parse_table(tbl: etree._Element, bin_data: dict[str, str]) -> Table:
    rows: list[list[Cell]] = []
    for tr in tbl:
        if _local(tr.tag) != "tr":
            continue
        row: list[Cell] = []
        for tc in tr:
            if _local(tc.tag) != "tc":
                continue
            row.append(_parse_cell(tc, bin_data))
        if row:
            rows.append(row)
    return Table(rows=rows)


def _parse_cell(tc: etree._Element, bin_data: dict[str, str]) -> Cell:
    rowspan = colspan = 1
    row = col = 0
    nested: list[Table] = []
    images: list[Image] = []

    for node in tc.iter():
        tag = _local(node.tag)
        if tag == "cellSpan":
            colspan = _to_int(node.get("colSpan"), 1)
            rowspan = _to_int(node.get("rowSpan"), 1)
        elif tag == "cellAddr":
            col = _to_int(node.get("colAddr"), 0)
            row = _to_int(node.get("rowAddr"), 0)
        elif tag == "tbl" and node is not tc:
            nested.append(_parse_table(node, bin_data))
        ref = node.get("binaryItemIDRef")
        if ref:
            images.append(Image(src=bin_data.get(ref, ref)))

    text = _cell_text(tc)
    return Cell(
        text=text,
        row=row,
        col=col,
        rowspan=rowspan,
        colspan=colspan,
        images=images,
        nested_tables=nested,
    )


def _cell_text(tc: etree._Element) -> str:
    """Join the cell's own paragraphs with ``\\n`` (excluding nested tables)."""

    lines: list[str] = []
    for paragraph in tc.iter():
        if _local(paragraph.tag) != "p":
            continue
        if _inside_nested_table(paragraph, tc):
            continue
        text = _paragraph_text(paragraph)
        if text:
            lines.append(text)
    return "\n".join(lines)


def _inside_nested_table(node: etree._Element, cell: etree._Element) -> bool:
    parent = node.getparent()
    while parent is not None and parent is not cell:
        if _local(parent.tag) == "tbl":
            return True
        parent = parent.getparent()
    return False


def _to_int(value: object, default: int) -> int:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
