"""Shared output type produced by every format adapter."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

_MEDIA_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".bmp": "image/bmp",
    ".gif": "image/gif",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
}


def media_type_for(name: str) -> str:
    return _MEDIA_TYPES.get(Path(name).suffix.lower(), "application/octet-stream")


@dataclass(frozen=True)
class ImageAsset:
    """An extracted image: its Markdown ``src`` reference plus the raw bytes.

    ``src`` is exactly the string emitted as ``![image](src)`` so chunks can be
    matched back to assets; ``data`` is persisted by the API and surfaced to the
    caller as a saved path (see ``ImageMeta``).
    """

    src: str
    data: bytes
    media_type: str


@dataclass(frozen=True)
class QualitySignals:
    """PDF text-quality signals used to flag scanned / mis-mapped documents."""

    chars_per_page: float = 0.0
    hangul_ratio: float = 0.0
    pua_ratio: float = 0.0
    control_ratio: float = 0.0
    needs_ocr: bool = False


@dataclass(frozen=True)
class MarkdownDocument:
    """Converted Markdown plus page boundaries and optional quality signals.

    ``pages`` keeps per-page Markdown so page-based overlap chunking has a
    reliable boundary; non-paginated formats put the whole document in one page.
    """

    markdown: str
    pages: list[str] = field(default_factory=list)
    quality: QualitySignals | None = None
    images: list[ImageAsset] = field(default_factory=list)
