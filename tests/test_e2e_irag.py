"""End-to-end tests against the real iRAG V2 PDF through the HTTP layer.

Exercises the full pipeline: upload -> format detection -> PDF conversion ->
chunking -> image extraction/save -> JSON response. Skipped if the sample PDF
is not present.
"""

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from chunker.app import app
from chunker.splitting import count_tokens_est

client = TestClient(app)

_PDF = next(Path(__file__).parent.glob("iRAG*.pdf"), None)
_DECIMAL = {
    "heading_pattern": r"^\d+\.\s",
    "subheading_pattern": r"^\d+\.\d+\.?\s",
    "sub_subheading_pattern": r"^\d+\.\d+\.\d+\.?\s",
}
_CHUNK_KEYS = {"file_name", "title", "sub_title", "third_title", "content", "images"}

pytestmark = pytest.mark.skipif(_PDF is None, reason="iRAG V2 PDF sample not present")


def _post(tmp_path, monkeypatch, data: dict) -> list[dict]:
    pdf_bytes = _PDF.read_bytes()
    monkeypatch.chdir(tmp_path)  # isolate outputs/ writes to a temp dir
    response = client.post(
        "/chunks", data=data, files={"file": (_PDF.name, pdf_bytes, "application/pdf")}
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_e2e_pattern_decimal_token_bounded(tmp_path, monkeypatch) -> None:
    chunks = _post(
        tmp_path,
        monkeypatch,
        {
            "chunking_type": "pattern",
            "max_chunk_size": "512",
            "size_unit": "tokens",
            **_DECIMAL,
        },
    )

    assert chunks, "expected at least one chunk"
    # Response contract: every chunk has exactly the documented keys.
    assert all(set(chunk) == _CHUNK_KEYS for chunk in chunks)
    # Empty-content chunks are dropped.
    assert all(chunk["content"].strip() for chunk in chunks)
    # Token bound is respected after secondary splitting.
    assert all(count_tokens_est(chunk["content"]) <= 512 for chunk in chunks)
    # Decimal scheme is classified into the right levels.
    assert any(re.match(r"^\d+\.\s", chunk["title"]) for chunk in chunks)
    assert any(re.match(r"^\d+\.\d+", chunk["sub_title"]) for chunk in chunks if chunk["sub_title"])
    assert any(
        re.match(r"^\d+\.\d+\.\d+", chunk["third_title"])
        for chunk in chunks
        if chunk["third_title"]
    )
    # Tables (if any) are never split across a chunk boundary.
    assert all(c["content"].count("<table>") == c["content"].count("</table>") for c in chunks)


def test_e2e_images_extracted_and_attached(tmp_path, monkeypatch) -> None:
    chunks = _post(
        tmp_path,
        monkeypatch,
        {"chunking_type": "pattern", **_DECIMAL},
    )

    referenced = [img for chunk in chunks for img in chunk["images"]]
    assert referenced, "iRAG V2 contains images; expected at least one attached"
    for image in referenced:
        assert Path(image["path"]).exists()           # bytes were actually saved
        assert image["media_type"].startswith("image/")
    # Every attached image is actually referenced in its chunk's content.
    assert all(img["src"] in chunk["content"] for chunk in chunks for img in chunk["images"])


def test_e2e_length_chunking_bounds_and_table_integrity(tmp_path, monkeypatch) -> None:
    chunks = _post(
        tmp_path,
        monkeypatch,
        {
            "chunking_type": "overlap",
            "overlap_basis": "length",
            "chunk_size": "1000",
            "overlap_size": "200",
        },
    )

    assert chunks
    assert all(chunk["title"] == "" for chunk in chunks)  # overlap mode: no titles
    assert all(c["content"].count("<table>") == c["content"].count("</table>") for c in chunks)
