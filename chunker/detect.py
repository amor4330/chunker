"""Format detection by magic bytes and internal structure.

Extensions are only a hint; the actual bytes decide. See SKILL §1.
"""

from __future__ import annotations

import zipfile
from enum import StrEnum
from io import BytesIO

_PDF_MAGIC = b"%PDF"
_ZIP_MAGIC = b"PK\x03\x04"
_OLE_MAGIC = bytes.fromhex("D0CF11E0A1B11AE1")


class DocumentFormat(StrEnum):
    PDF = "pdf"
    HWPX = "hwpx"
    HWP = "hwp"


def detect_format(file_bytes: bytes) -> DocumentFormat:
    """Return the detected :class:`DocumentFormat` or raise ``ValueError``."""

    if file_bytes.startswith(_PDF_MAGIC):
        return DocumentFormat.PDF
    if file_bytes.startswith(_ZIP_MAGIC):
        if _is_hwpx_zip(file_bytes):
            return DocumentFormat.HWPX
        raise ValueError("ZIP file is not an HWPX (no Contents/section*.xml).")
    if file_bytes.startswith(_OLE_MAGIC):
        # OLE/CFB container. HWP (HWP5) is the only OLE format we support; the
        # adapter validates further (e.g. the FileHeader stream).
        return DocumentFormat.HWP
    raise ValueError("Unsupported or unrecognized file format.")


def _is_hwpx_zip(file_bytes: bytes) -> bool:
    try:
        with zipfile.ZipFile(BytesIO(file_bytes)) as archive:
            return any(
                name.startswith("Contents/section") and name.endswith(".xml")
                for name in archive.namelist()
            )
    except zipfile.BadZipFile:
        return False
