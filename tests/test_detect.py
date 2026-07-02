from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from chunker.detect import DocumentFormat, detect_format


def _zip_with(name: str, data: bytes = b"x") -> bytes:
    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
        archive.writestr(name, data)
    return buffer.getvalue()


def test_detects_pdf() -> None:
    assert detect_format(b"%PDF-1.7\n...") == DocumentFormat.PDF


def test_detects_hwpx_by_section_xml() -> None:
    assert detect_format(_zip_with("Contents/section0.xml")) == DocumentFormat.HWPX


def test_detects_hwp_by_ole_magic() -> None:
    ole = bytes.fromhex("D0CF11E0A1B11AE1") + b"\x00" * 16
    assert detect_format(ole) == DocumentFormat.HWP


def test_zip_without_section_xml_is_rejected() -> None:
    with pytest.raises(ValueError):
        detect_format(_zip_with("word/document.xml"))


def test_unknown_bytes_are_rejected() -> None:
    with pytest.raises(ValueError):
        detect_format(b"just some text")
