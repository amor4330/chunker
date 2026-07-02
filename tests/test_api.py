from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import fitz
from fastapi.testclient import TestClient

from chunker.app import app


client = TestClient(app)


def test_rejects_unsupported_file_extension() -> None:
    response = client.post(
        "/chunks",
        data={"chunking_type": "overlap"},
        files={"file": ("sample.txt", b"text", "text/plain")},
    )

    assert response.status_code == 400


def test_save_markdown_false_does_not_create_file(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    response = client.post(
        "/chunks",
        data={"chunking_type": "overlap", "chunk_size": "5", "overlap_size": "1"},
        files={"file": ("sample.hwpx", _make_hwpx("hello world"), "application/octet-stream")},
    )

    assert response.status_code == 200
    assert not Path("outputs/markdown").exists()


def test_save_markdown_true_creates_unique_files(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    payload = {
        "chunking_type": "overlap",
        "chunk_size": "100",
        "overlap_size": "20",
        "save_markdown": "true",
    }

    first = client.post(
        "/chunks",
        data=payload,
        files={"file": ("sample.hwpx", _make_hwpx("hello"), "application/octet-stream")},
    )
    second = client.post(
        "/chunks",
        data=payload,
        files={"file": ("sample.hwpx", _make_hwpx("hello again"), "application/octet-stream")},
    )

    assert first.status_code == 200
    assert second.status_code == 200
    assert len(list(Path("outputs/markdown").glob("sample*.md"))) == 2


def test_hwpx_page_overlap_returns_400() -> None:
    response = client.post(
        "/chunks",
        data={"chunking_type": "overlap", "overlap_basis": "page"},
        files={"file": ("sample.hwpx", _make_hwpx("hello"), "application/octet-stream")},
    )

    assert response.status_code == 400


def test_pattern_endpoint_returns_json_list() -> None:
    markdown_text = "1. 대제목\n본문"
    response = client.post(
        "/chunks",
        data={"chunking_type": "pattern"},
        files={"file": ("sample.hwpx", _make_hwpx(markdown_text), "application/octet-stream")},
    )

    assert response.status_code == 200
    assert response.json() == [
        {
            "file_name": "sample.hwpx",
            "title": "",
            "sub_title": "",
            "third_title": "",
            "content": markdown_text,
            "images": [],
        }
    ]


def test_korean_law_preset_via_api() -> None:
    markdown_text = "제1장 총칙\n제1조(목적) 이 규정은 인사관리를 정한다."
    response = client.post(
        "/chunks",
        data={"chunking_type": "pattern", "heading_preset": "korean_law"},
        files={"file": ("sample.hwpx", _make_hwpx(markdown_text), "application/octet-stream")},
    )

    assert response.status_code == 200
    chunks = response.json()
    assert len(chunks) == 1
    assert chunks[0]["title"] == "제1장 총칙"
    assert chunks[0]["third_title"] == "제1조(목적)"
    assert chunks[0]["content"] == "이 규정은 인사관리를 정한다."


def test_unknown_preset_returns_400() -> None:
    response = client.post(
        "/chunks",
        data={"chunking_type": "pattern", "heading_preset": "nope"},
        files={"file": ("sample.hwpx", _make_hwpx("제1조(목적) x"), "application/octet-stream")},
    )

    assert response.status_code == 400


def test_custom_heading_pattern_via_api() -> None:
    markdown_text = "# 1.1. 목적\n본문 내용"
    response = client.post(
        "/chunks",
        data={
            "chunking_type": "pattern",
            "pattern": "subheading",
            "subheading_pattern": r"^\d+\.\d+\.\s",
        },
        files={"file": ("sample.hwpx", _make_hwpx(markdown_text), "application/octet-stream")},
    )

    assert response.status_code == 200
    assert response.json()[0]["sub_title"] == "1.1. 목적"


def test_disable_level_via_token() -> None:
    markdown_text = "# 1. 대제목\nbody\n# 가. 소제목\nmore"
    response = client.post(
        "/chunks",
        data={"chunking_type": "pattern", "pattern": "sub_subheading", "sub_subheading_pattern": "none"},
        files={"file": ("sample.hwpx", _make_hwpx(markdown_text), "application/octet-stream")},
    )

    assert response.status_code == 200
    assert all(chunk["third_title"] == "" for chunk in response.json())


def test_invalid_heading_pattern_returns_400() -> None:
    response = client.post(
        "/chunks",
        data={"chunking_type": "pattern", "pattern": "heading", "heading_pattern": "^(\\d+"},
        files={"file": ("sample.hwpx", _make_hwpx("# 1. x\ny"), "application/octet-stream")},
    )

    assert response.status_code == 400


def test_pdf_page_overlap() -> None:
    response = client.post(
        "/chunks",
        data={"chunking_type": "overlap", "overlap_basis": "page", "overlap_size": "3"},
        files={"file": ("sample.pdf", _make_pdf(["first page", "second page"]), "application/pdf")},
    )

    assert response.status_code == 200
    chunks = response.json()
    assert len(chunks) == 2
    assert chunks[1]["content"].startswith(chunks[0]["content"][-3:])


def _make_hwpx(text: str) -> bytes:
    xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<root xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph">
  <hp:p><hp:run><hp:t>{text}</hp:t></hp:run></hp:p>
</root>
"""
    path = Path("sample.hwpx")
    with ZipFile(path, "w", ZIP_DEFLATED) as archive:
        archive.writestr("Contents/section0.xml", xml)
    data = path.read_bytes()
    path.unlink()
    return data


def _make_pdf(pages: list[str]) -> bytes:
    document = fitz.open()
    for text in pages:
        page = document.new_page()
        page.insert_text((72, 72), text)
    return document.tobytes()
