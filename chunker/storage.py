from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from chunker.document import ImageAsset
from chunker.models import ImageMeta


def save_image_files(
    assets: list[ImageAsset],
    filename: str,
    output_dir: Path = Path("outputs/images"),
) -> dict[str, ImageMeta]:
    """Persist extracted images and return a ``src -> ImageMeta`` manifest.

    Each document gets its own ``outputs/images/{stem}_{uuid}`` directory so
    repeated uploads of the same file never overwrite each other.
    """

    if not assets:
        return {}

    stem = Path(filename).stem or "document"
    doc_dir = output_dir / f"{stem}_{uuid4().hex[:8]}"
    doc_dir.mkdir(parents=True, exist_ok=True)

    manifest: dict[str, ImageMeta] = {}
    used: set[str] = set()
    for asset in assets:
        if asset.src in manifest:
            continue
        name = _unique_name(Path(asset.src).name or "image", used)
        used.add(name)
        target = doc_dir / name
        target.write_bytes(asset.data)
        manifest[asset.src] = ImageMeta(
            src=asset.src, path=str(target), media_type=asset.media_type
        )
    return manifest


def _unique_name(name: str, used: set[str]) -> str:
    if name not in used:
        return name
    stem, dot, suffix = name.rpartition(".")
    base = stem if dot else name
    ext = f".{suffix}" if dot else ""
    counter = 1
    while f"{base}_{counter}{ext}" in used:
        counter += 1
    return f"{base}_{counter}{ext}"


def save_markdown_file(filename: str, markdown: str, output_dir: Path = Path("outputs/markdown")) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)

    source = Path(filename)
    stem = source.stem or "document"
    target = output_dir / f"{stem}.md"
    if target.exists():
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
        target = output_dir / f"{stem}_{timestamp}_{uuid4().hex[:8]}.md"

    target.write_text(markdown, encoding="utf-8")
    return target
