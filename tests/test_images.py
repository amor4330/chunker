from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

from chunker.chunking import attach_images
from chunker.document import ImageAsset
from chunker.hwpx_md import convert_hwpx_to_markdown
from chunker.models import Chunk, ImageMeta
from chunker.storage import save_image_files

_NS = (
    'xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph" '
    'xmlns:hc="http://www.hancom.co.kr/hwpml/2011/core"'
)


def test_attach_images_matches_and_dedupes_refs() -> None:
    chunks = [
        Chunk(content="text ![image](a.png) more ![image](a.png) and ![image](b.png)"),
        Chunk(content="no images here"),
    ]
    manifest = {
        "a.png": ImageMeta(src="a.png", path="/out/a.png", media_type="image/png"),
        "b.png": ImageMeta(src="b.png", path="/out/b.png", media_type="image/png"),
    }

    attach_images(chunks, manifest)

    assert [img.src for img in chunks[0].images] == ["a.png", "b.png"]
    assert chunks[1].images == []


def test_save_image_files_writes_files_and_manifest(tmp_path) -> None:
    assets = [
        ImageAsset(src="BinData/image1.png", data=b"PNGDATA", media_type="image/png"),
        ImageAsset(src="BIN0002.bmp", data=b"BMPDATA", media_type="image/bmp"),
    ]

    manifest = save_image_files(assets, "report.pdf", output_dir=tmp_path)

    assert set(manifest) == {"BinData/image1.png", "BIN0002.bmp"}
    saved = manifest["BinData/image1.png"]
    assert saved.media_type == "image/png"
    assert open(saved.path, "rb").read() == b"PNGDATA"


def test_hwpx_extracts_referenced_bindata_image() -> None:
    section = (
        "<hp:p><hp:run><hp:t>그림 설명</hp:t></hp:run></hp:p>"
        '<hp:p><hp:run><hp:pic><hc:img binaryItemIDRef="image1"/></hp:pic></hp:run></hp:p>'
    )
    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
        archive.writestr("Contents/section0.xml", f'<?xml version="1.0"?>\n<root {_NS}>{section}</root>')
        archive.writestr("BinData/image1.png", b"\x89PNG\r\n\x1a\n-bytes")

    document = convert_hwpx_to_markdown(buffer.getvalue())

    assert "![image](BinData/image1.png)" in document.markdown
    assert len(document.images) == 1
    assert document.images[0].src == "BinData/image1.png"
    assert document.images[0].media_type == "image/png"
    assert document.images[0].data == b"\x89PNG\r\n\x1a\n-bytes"
