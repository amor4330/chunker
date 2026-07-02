"""PDF -> Markdown adapter.

Uses ``pymupdf4llm`` for clean Markdown (headings, Hangul, no PUA breakage) and
keeps per-page Markdown so page-based overlap chunking has reliable boundaries.
Text-quality signals are computed directly from the extracted characters so a
scanned or font-broken PDF can be flagged with ``needs_ocr`` (see SKILL §2 PDF).
"""

from __future__ import annotations

import re
import tempfile
from pathlib import Path

import fitz
import pymupdf4llm

from chunker.document import ImageAsset, MarkdownDocument, QualitySignals, media_type_for

_HANGUL = range(0xAC00, 0xD7A3 + 1)
_PUA = range(0xE000, 0xF8FF + 1)

_MIN_CHARS_PER_PAGE = 20.0
_MAX_PUA_RATIO = 0.2

# Any markdown image reference: ![alt](path)
_IMAGE_REF_RE = re.compile(r"!\[[^\]]*\]\(([^)]+)\)")
# pymupdf4llm leaves un-extractable images as a placeholder; normalize as fallback.
_OMITTED_IMAGE_RE = re.compile(r"\*\*==>.*?intentionally omitted.*?<==\*\*", re.DOTALL)


def convert_pdf_to_markdown(file_bytes: bytes) -> MarkdownDocument:
    with fitz.open(stream=file_bytes, filetype="pdf") as document:
        raw_text = "".join(page.get_text("text") for page in document)
        page_count = document.page_count
        # write_images renders each picture to disk and references it inline, so we
        # can hand the bytes to the caller (basename refs, real assets).
        with tempfile.TemporaryDirectory() as image_dir:
            page_chunks = pymupdf4llm.to_markdown(
                document,
                page_chunks=True,
                write_images=True,
                image_path=image_dir,
                image_format="png",
                show_progress=False,
            )
            pages: list[str] = []
            assets: dict[str, ImageAsset] = {}
            for chunk in page_chunks:
                text = _OMITTED_IMAGE_RE.sub("", str(chunk.get("text", "")))
                pages.append(_rewrite_image_refs(text, image_dir, assets).strip())

    markdown = "\n\n".join(page for page in pages if page)
    quality = _quality_signals(raw_text, page_count)
    return MarkdownDocument(markdown=markdown, pages=pages, quality=quality, images=list(assets.values()))


def _rewrite_image_refs(text: str, image_dir: str, assets: dict[str, ImageAsset]) -> str:
    """Rewrite written-image refs to ``![image](basename)`` and collect bytes."""

    def replace(match: re.Match[str]) -> str:
        path = match.group(1)
        name = Path(path).name
        file = Path(path) if Path(path).is_absolute() else Path(image_dir) / name
        if not file.exists():
            return match.group(0)
        if name not in assets:
            assets[name] = ImageAsset(src=name, data=file.read_bytes(), media_type=media_type_for(name))
        return f"![image]({name})"

    return _IMAGE_REF_RE.sub(replace, text)


def _quality_signals(text: str, page_count: int) -> QualitySignals:
    total = len(text)
    pages = max(page_count, 1)
    if total == 0:
        return QualitySignals(chars_per_page=0.0, needs_ocr=True)

    hangul = sum(1 for ch in text if ord(ch) in _HANGUL)
    pua = sum(1 for ch in text if ord(ch) in _PUA)
    control = sum(1 for ch in text if ord(ch) < 0x20 and ch not in "\t\n\r")

    chars_per_page = total / pages
    pua_ratio = pua / total
    needs_ocr = chars_per_page < _MIN_CHARS_PER_PAGE or pua_ratio > _MAX_PUA_RATIO
    return QualitySignals(
        chars_per_page=chars_per_page,
        hangul_ratio=hangul / total,
        pua_ratio=pua_ratio,
        control_ratio=control / total,
        needs_ocr=needs_ocr,
    )
