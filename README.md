## HWP/HWPX/PDF Markdown Chunker

FastAPI service that accepts an HWP, HWPX, or PDF file, converts it to Markdown,
and returns chunks as a JSON list.

Conversion preserves document structure rather than settling for plain text:
tables keep merged cells (`rowspan`/`colspan`) and images, and every format is
serialized through one shared path so output stays consistent.

### Architecture

```
detect.py      magic-byte + structure detection (%PDF / PK+section*.xml / OLE)
serialize.py   shared IR (Paragraph / Table / Cell / Image) -> one Markdown serializer
hwpx_md.py     zipfile + lxml: <tbl>/<tr>/<tc>/<cellSpan>/<cellAddr> -> IR + BinData images
hwp_md.py      pyhwp event-walk -> IR (falls back to hwp5html XSLT on failure)
pdf_md.py      pymupdf4llm + text-quality signals (needs_ocr) + image extraction
splitting.py   table-aware, size-bounded splitter (shared by length and pattern)
chunking.py    overlap (length / page) and pattern chunking + image metadata
app.py         POST /chunks
```

Serialization policy (one place, `serialize.py`):

- Simple table (no merged cells) → GFM pipe table.
- Any `rowspan > 1` / `colspan > 1` (or a nested table) → HTML `<table>`
  (`rowspan="1"`/`colspan="1"` omitted, first row `<th>`, cell line breaks `<br>`).
- Images → `![image](src)`; two blank lines after every table.

### Run

```bash
uv run uvicorn chunker.app:app --reload
```

### API

`POST /chunks` with `multipart/form-data`:

- `file`: `.hwp`, `.hwpx`, or `.pdf` (format is detected from bytes, not the extension)
- `chunking_type`: `overlap` or `pattern`
- `save_markdown`: `true` or `false`, defaults to `false`
- `overlap_basis`: `length` or `page`, defaults to `length` (`page` is PDF-only)
- `chunk_size`: defaults to `1000` (overlap + length)
- `overlap_size`: defaults to `200`
- `max_chunk_size`: optional. A `pattern` chunk larger than this is
  secondary-split into multiple chunks that keep the same heading metadata.
- `size_unit`: `chars` (default), `tokens` (dependency-free Korean-aware estimate),
  or `tiktoken` (accurate; needs the optional `tokens` extra). Sets the unit for
  `chunk_size` / `max_chunk_size`.

Pattern-chunking heading detection:

- `heading_preset`: a named scheme that sets the per-level base rules:
  - `korean_outline` (default) — `1.` / `1)` / `가.`
  - `decimal` — `1.` / `1.1.` / `1.1.1.` (proposals, reports)
  - `korean_law` — `제N장` / `제N절` / `제N조` plus `부칙`/`[별표]`/`[별지]`/`[서식]` (article/supplement chunks; inline header+body)
  - `korean_law_chapter` — `제N장` only (chapter-level chunks)
- `heading_pattern` / `subheading_pattern` / `sub_subheading_pattern`: optional regexes
  that override a level on top of the preset (or the default). Matched start-anchored
  against the heading text (after `#` and surrounding backticks/bold are stripped);
  levels are tried heading→subheading→sub_subheading, so patterns should be mutually
  exclusive. An invalid regex returns 400. To **disable** a level pass `none` (or
  `off` / `-`) — HTTP collapses an empty value to "missing", so an empty string can't.
- `max_heading_len`: optional. Best-effort heading detection on lines with **no `#`
  marker** (HWP/HWPX, whose converters don't emit heading markers): a pattern-matching
  line up to this length counts as a heading. Unset (default), only `#`-marked lines
  are heading candidates.

The response is always a JSON list. Tables are never split mid-table; when a
chunk contains image references, `images` carries the saved-file metadata:

```json
[
  {
    "file_name": "report.pdf",
    "title": "",
    "sub_title": "",
    "third_title": "",
    "content": "...![image](BIN0003.bmp)...",
    "images": [
      {"src": "BIN0003.bmp", "path": "outputs/images/doc_ab12cd/BIN0003.bmp", "media_type": "image/bmp"}
    ]
  }
]
```

`file_name` is the uploaded file's name. `title` / `sub_title` / `third_title` are
the heading / subheading / sub-subheading levels (the override params keep the
level names: `heading_pattern` / `subheading_pattern` / `sub_subheading_pattern`).
Images are always extracted and saved under `outputs/images/{doc}_{id}/`; each
chunk's `images` lists the assets its content references (`[]` when none).

### Chunking modes

- **overlap + length** — split by `chunk_size` with `overlap_size` carried into the
  next chunk. `<table>` blocks and pipe tables are **atomic** (never split mid-table);
  an oversized table is split at row boundaries with the header repeated.
- **overlap + page** — split per PDF page, carrying the previous page's tail (PDF only).
- **pattern** — one chunk per heading (see below); `max_chunk_size` secondary-splits an
  oversized section with the table-aware splitter, copying the heading metadata.

### Pattern chunking

Headings are classified by **title text** (the number of `#` is ignored), and each
chunk carries its full `title` / `sub_title` / `third_title` hierarchy. There is no
separate depth selector: the chunk boundary is the **deepest enabled level**. To make
coarser chunks, disable the deeper levels —

- `sub_subheading_pattern=none` → break at subheading
- `subheading_pattern=none` + `sub_subheading_pattern=none` → break at heading

The default scheme (`korean_outline`) maps numbering to response fields:

- `1. 대제목` → `title`
- `1) 중제목` → `sub_title`
- `가. 소제목` → `third_title`

For other numbering, choose a `heading_preset` (e.g. `decimal` for `1.` / `1.1.` /
`1.1.1.`) or override per level. A heading line matching none of the enabled patterns
stays in `content`.

**Korean law** (`heading_preset=korean_law`): articles run header and body on one
line (`제17조(목적) 본문…`); the title is bounded by the closing paren and the rest
of the line stays as body. Tail supplement titles such as `부칙`, `[별표 N]`,
`[별지 제N호서식]`, and `[서식 N]` also start chunks so appendices do not get
swallowed by the last article. `korean_law_chapter` chunks at the 장 (chapter)
level.

**Format note.** PDF goes through pymupdf4llm, which marks headings with `#`
(font/structure based), so pattern chunking is reliable there. HWP/HWPX
converters emit plain paragraphs with no `#`, so heading detection needs
`max_heading_len` and is **best-effort**: in dense documents a numbered heading
and a numbered body clause are textually identical, so some false positives are
unavoidable. Tighten with a stricter `heading_pattern` (e.g. `^\d{1,2}\.\s` to
exclude a `2026.` year) plus a small `max_heading_len`.

### Test

```bash
uv run pytest
```

### HWP conversion

HWP is parsed by walking `pyhwp`'s model events (`Hwp5File.events()`) directly
into the shared IR — skipping the `hwp5html` XSLT/XHTML pipeline that dominated
runtime. A 2.4 MB proposal-style `.hwp` (hundreds of tables, merged cells, images)
went from ~697 s to ~2 s while keeping the same output. If the event walk ever
fails, it falls back to the slower `hwp5html` path automatically.

### Dependencies

- Core: `fastapi`, `uvicorn`, `python-multipart`, `pymupdf`, `pymupdf4llm`, `lxml`,
  `pyhwp`, `six`
- Optional:
  - `tiktoken` (for `size_unit=tiktoken`) — `uv sync --extra tokens`. Any
    tiktoken-compatible tokenizer (e.g. tokendagger) drops in via the same `size_fn`.

### Known limitations

- `overlap_basis=page` overlap tails are not yet table-aware (the main page body
  is; only the carried-over tail may clip a table). `length` and `pattern` are
  fully table-aware.
- Out of scope (per the `doc2md-chunker` skill): corrupt-file recovery,
  encrypted HWP, HWP3/Johab, formatting-preserving round trips, and any path
  that needs LibreOffice.
