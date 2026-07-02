from __future__ import annotations

from fastapi import FastAPI, File, Form, HTTPException, UploadFile

from chunker.chunking import (
    attach_images,
    build_heading_patterns,
    chunk_by_length,
    chunk_by_page,
    chunk_by_pattern,
    preset_inline,
)
from chunker.converters import DocumentFormat, convert, detect_format
from chunker.models import Chunk, ChunkingType, OverlapBasis, SizeUnit
from chunker.splitting import resolve_size_fn
from chunker.storage import save_image_files, save_markdown_file

app = FastAPI(title="HWP/HWPX/PDF Markdown Chunker")

# Page-based overlap needs a reliable page model; only PDF has one here.
_PAGINATED_FORMATS = {DocumentFormat.PDF}

# HTTP collapses an empty form field to "missing", so a level can't be disabled
# by sending an empty pattern. Accept an explicit token instead (-> "" = disable).
_DISABLE_TOKENS = {"none", "off", "-"}


def _pattern_arg(raw: str | None) -> str | None:
    """Map a disable token to "" (disable); leave None (default) / regex as-is."""

    if raw is not None and raw.strip().lower() in _DISABLE_TOKENS:
        return ""
    return raw


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/chunks", response_model=list[Chunk])
async def create_chunks(
    file: UploadFile = File(...),
    chunking_type: ChunkingType = Form(...),
    save_markdown: bool = Form(False),
    overlap_basis: OverlapBasis = Form(OverlapBasis.LENGTH),
    chunk_size: int = Form(1000),
    overlap_size: int = Form(200),
    max_chunk_size: int | None = Form(None),
    size_unit: SizeUnit = Form(SizeUnit.CHARS),
    heading_preset: str | None = Form(None),
    heading_pattern: str | None = Form(None),
    subheading_pattern: str | None = Form(None),
    sub_subheading_pattern: str | None = Form(None),
    max_heading_len: int | None = Form(None),
) -> list[Chunk]:
    file_bytes = await file.read()

    try:
        document_format = detect_format(file_bytes)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    wants_page = chunking_type == ChunkingType.OVERLAP and overlap_basis == OverlapBasis.PAGE
    if wants_page and document_format not in _PAGINATED_FORMATS:
        raise HTTPException(
            status_code=400,
            detail=f"{document_format} does not support page-based chunking. Use length basis.",
        )
    try:
        document = convert(file_bytes, document_format)
        size_fn = resolve_size_fn(size_unit)
        heading_patterns = build_heading_patterns(
            _pattern_arg(heading_pattern),
            _pattern_arg(subheading_pattern),
            _pattern_arg(sub_subheading_pattern),
            preset=heading_preset,
        )
        inline_headings = preset_inline(heading_preset)

        # Images are always extracted and saved; chunks reference them by path.
        image_manifest = save_image_files(document.images, file.filename or "document")
        if save_markdown:
            save_markdown_file(file.filename or "document", document.markdown)

        if chunking_type == ChunkingType.OVERLAP:
            if overlap_basis == OverlapBasis.PAGE:
                chunks = chunk_by_page(document.pages, overlap_size)
            else:
                chunks = chunk_by_length(document.markdown, chunk_size, overlap_size, size_fn)
        else:  # pattern
            chunks = chunk_by_pattern(
                document.markdown,
                max_size=max_chunk_size,
                overlap=overlap_size,
                size_fn=size_fn,
                patterns=heading_patterns,
                inline_headings=inline_headings,
                max_heading_len=max_heading_len,
            )
        chunks = attach_images(chunks, image_manifest)
        for chunk in chunks:
            chunk.file_name = file.filename or ""
        return chunks
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
