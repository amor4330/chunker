"""Format-detection router: bytes -> the right adapter -> MarkdownDocument.

Each adapter (HWPX / HWP / PDF) converts to the shared IR and serializes through
the single path in :mod:`chunker.serialize`, so output stays consistent.
"""

from __future__ import annotations

from chunker.detect import DocumentFormat, detect_format
from chunker.document import MarkdownDocument
from chunker.hwp_md import convert_hwp_to_markdown
from chunker.hwpx_md import convert_hwpx_to_markdown
from chunker.pdf_md import convert_pdf_to_markdown

__all__ = [
    "DocumentFormat",
    "MarkdownDocument",
    "convert",
    "convert_to_markdown",
    "detect_format",
]

_CONVERTERS = {
    DocumentFormat.PDF: convert_pdf_to_markdown,
    DocumentFormat.HWPX: convert_hwpx_to_markdown,
    DocumentFormat.HWP: convert_hwp_to_markdown,
}


def convert(file_bytes: bytes, document_format: DocumentFormat) -> MarkdownDocument:
    """Convert already-detected bytes with the matching adapter."""

    return _CONVERTERS[document_format](file_bytes)


def convert_to_markdown(file_bytes: bytes) -> tuple[MarkdownDocument, DocumentFormat]:
    """Detect the format from the bytes and convert to Markdown.

    Returns the document and the detected format (the caller may need the format
    to reject, e.g., page-based chunking for HWP/HWPX).
    """

    document_format = detect_format(file_bytes)
    return convert(file_bytes, document_format), document_format
