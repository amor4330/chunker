"""Table-aware, size-bounded splitting shared by length and pattern chunking.

The Markdown we split is produced by :mod:`chunker.serialize`, so table regions
are well-formed: a merged-cell table is an HTML ``<table>...</table>`` block and a
simple table is a contiguous run of pipe rows. We segment the Markdown into atomic
blocks (tables are never split across chunks), then greedily pack blocks into
chunks bounded by ``size_fn`` (characters by default, pluggable for tokens). A
single oversized block is sub-split: text at paragraph/line/char boundaries
(carrying ``overlap``), a table at row boundaries with the header repeated.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

SizeFn = Callable[[str], int]

_HANGUL_START = 0xAC00
_HANGUL_END = 0xD7A3

_PIPE_ROW = re.compile(r"^\s*\|.*\|\s*$")
_PIPE_SEP = re.compile(r"^\s*\|[\s:|-]+\|\s*$")
_TR = re.compile(r"<tr>.*?</tr>", re.DOTALL)
_TEXT_SEPARATORS = ("\n\n", "\n", ". ", " ")


# --- size functions (pluggable via size_fn) --------------------------------


def count_chars(text: str) -> int:
    return len(text)


def count_tokens_est(text: str) -> int:
    """Dependency-free token estimate: Hangul ~1 tok/char, others ~0.3 tok/char."""

    hangul = sum(1 for ch in text if _HANGUL_START <= ord(ch) <= _HANGUL_END)
    other = len(text) - hangul
    return hangul + round(other * 0.3)


def make_tiktoken_counter(encoding: str = "cl100k_base") -> SizeFn:
    """Accurate token counter via tiktoken (optional dependency)."""

    try:
        import tiktoken
    except ImportError as exc:  # optional dependency
        raise ValueError(
            "size_unit='tiktoken' requires the optional 'tiktoken' dependency."
        ) from exc

    enc = tiktoken.get_encoding(encoding)
    return lambda text: len(enc.encode(text))


def resolve_size_fn(unit: str) -> SizeFn:
    """Map a ``size_unit`` value to a size function (pluggable: e.g. tokendagger)."""

    if unit == "tokens":
        return count_tokens_est
    if unit == "tiktoken":
        return make_tiktoken_counter()
    return count_chars


# --- block segmentation ----------------------------------------------------


@dataclass
class Block:
    text: str
    is_table: bool


def segment_blocks(markdown: str) -> list[Block]:
    """Split Markdown into atomic blocks: tables (atomic) and text paragraphs."""

    lines = markdown.split("\n")
    blocks: list[Block] = []
    text_buffer: list[str] = []

    def flush_text() -> None:
        if not text_buffer:
            return
        raw = "\n".join(text_buffer)
        for paragraph in re.split(r"\n\s*\n", raw):
            if paragraph.strip():
                blocks.append(Block(paragraph.strip("\n"), is_table=False))
        text_buffer.clear()

    i = 0
    while i < len(lines):
        line = lines[i]
        if line.strip() == "<table>":
            end = i
            while end < len(lines) and lines[end].strip() != "</table>":
                end += 1
            flush_text()
            blocks.append(Block("\n".join(lines[i : end + 1]), is_table=True))
            i = end + 1
        elif _PIPE_ROW.match(line) and i + 1 < len(lines) and _PIPE_SEP.match(lines[i + 1]):
            end = i
            while end < len(lines) and _PIPE_ROW.match(lines[end]):
                end += 1
            flush_text()
            blocks.append(Block("\n".join(lines[i:end]), is_table=True))
            i = end
        else:
            text_buffer.append(line)
            i += 1

    flush_text()
    return blocks


# --- public API ------------------------------------------------------------


def split_markdown(
    markdown: str,
    max_size: int,
    overlap: int,
    size_fn: SizeFn = count_chars,
) -> list[str]:
    """Split Markdown into chunks <= ``max_size`` (by ``size_fn``), tables atomic."""

    if not markdown.strip():
        return []

    units: list[str] = []
    for block in segment_blocks(markdown):
        if block.is_table:
            units.extend(_split_table(block.text, max_size, size_fn))
        elif size_fn(block.text) <= max_size:
            units.append(block.text)
        else:
            units.extend(_split_text(block.text, max_size, overlap, size_fn))

    return _pack_units(units, max_size, size_fn)


def _pack_units(units: list[str], max_size: int, size_fn: SizeFn) -> list[str]:
    # Measure the actual joined string (size functions like the token estimate
    # are not additive), so a packed chunk never overshoots ``max_size``.
    chunks: list[str] = []
    current = ""
    for unit in units:
        candidate = unit if not current else f"{current}\n\n{unit}"
        if current and size_fn(candidate) > max_size:
            chunks.append(current)
            current = unit
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks


# --- oversized text splitting (recursive separators -> char window) --------


def _split_text(text: str, max_size: int, overlap: int, size_fn: SizeFn) -> list[str]:
    if size_fn(text) <= max_size:
        return [text]
    for separator in _TEXT_SEPARATORS:
        if separator in text:
            parts = text.split(separator)
            if len(parts) > 1:
                return _pack_strings(parts, separator, max_size, overlap, size_fn)
    return _char_windows(text, max_size, overlap, size_fn)


def _pack_strings(
    parts: list[str], separator: str, max_size: int, overlap: int, size_fn: SizeFn
) -> list[str]:
    units: list[str] = []
    current = ""
    for part in parts:
        candidate = part if not current else current + separator + part
        if size_fn(candidate) <= max_size:
            current = candidate
            continue
        if current:
            units.append(current)
            current = ""
        if size_fn(part) <= max_size:
            current = part
        else:
            units.extend(_split_text(part, max_size, overlap, size_fn))
    if current:
        units.append(current)
    return units


def _char_windows(text: str, max_size: int, overlap: int, size_fn: SizeFn) -> list[str]:
    windows: list[str] = []
    start = 0
    while start < len(text):
        cut = max(_prefix_fit(text[start:], max_size, size_fn), 1)
        end = start + cut
        windows.append(text[start:end])
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return windows


def _prefix_fit(text: str, max_size: int, size_fn: SizeFn) -> int:
    """Largest prefix length whose ``size_fn`` is <= ``max_size`` (binary search)."""

    if size_fn(text) <= max_size:
        return len(text)
    low, high = 1, len(text)
    while low < high:
        mid = (low + high + 1) // 2
        if size_fn(text[:mid]) <= max_size:
            low = mid
        else:
            high = mid - 1
    return low


# --- oversized table splitting (row boundaries, header repeated) -----------


def _split_table(table: str, max_size: int, size_fn: SizeFn) -> list[str]:
    if size_fn(table) <= max_size:
        return [table]
    if table.lstrip().startswith("<table>"):
        return _split_html_table(table, max_size, size_fn)
    return _split_pipe_table(table, max_size, size_fn)


def _split_html_table(table: str, max_size: int, size_fn: SizeFn) -> list[str]:
    rows = _TR.findall(table)
    if len(rows) <= 1:
        return [table]
    header, body = rows[0], rows[1:]

    def render(group: list[str]) -> str:
        return "<table>\n" + "\n".join(group) + "\n</table>"

    units: list[str] = []
    current = [header]
    for row in body:
        if len(current) > 1 and size_fn(render(current + [row])) > max_size:
            units.append(render(current))
            current = [header, row]
        else:
            current.append(row)
    units.append(render(current))
    return units


def _split_pipe_table(table: str, max_size: int, size_fn: SizeFn) -> list[str]:
    lines = table.split("\n")
    if len(lines) < 3:
        return [table]
    header, body = lines[:2], lines[2:]

    def render(group: list[str]) -> str:
        return "\n".join(header + group)

    units: list[str] = []
    current: list[str] = []
    for row in body:
        if current and size_fn(render(current + [row])) > max_size:
            units.append(render(current))
            current = [row]
        else:
            current.append(row)
    units.append(render(current))
    return units
