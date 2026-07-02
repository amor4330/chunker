from __future__ import annotations

import re
from dataclasses import dataclass

from chunker.models import Chunk, ImageMeta
from chunker.splitting import SizeFn, count_chars, split_markdown

_IMAGE_REF_RE = re.compile(r"!\[image\]\(([^)]+)\)")


# Default heading-level rules (the "1." / "1)" / "가." convention). These are
# defaults only — callers may override any level with their own regex, e.g. a
# decimal scheme like "1." / "1.1." / "1.1.1." (see build_heading_patterns), or
# pick a named preset (see HEADING_PRESETS).
HEADING_RE = re.compile(r"^\d+\.\s+\S")
SUBHEADING_RE = re.compile(r"^\d+\)\s+\S")
SUB_SUBHEADING_RE = re.compile(r"^[가-힣]\.\s+\S")
MARKDOWN_HEADING_RE = re.compile(r"^\s*#+\s*(?P<title>.+?)\s*$")


@dataclass(frozen=True)
class HeadingPatterns:
    """Regexes that classify a heading line's level by its text (after ``#``).

    Matched with ``re.match`` against the title, so they are start-anchored.
    """

    # ``None`` disables that level (no heading is ever classified at it).
    heading: re.Pattern | None = HEADING_RE
    subheading: re.Pattern | None = SUBHEADING_RE
    sub_subheading: re.Pattern | None = SUB_SUBHEADING_RE


DEFAULT_HEADING_PATTERNS = HeadingPatterns()


# --- Korean-law structure: 장(Chapter) / 절(Section) / 조(Article) ----------
# 장/절 are standalone lines, so their pattern consumes the whole line (".*") and
# the line name (e.g. "총칙") becomes part of the title. 조 headers run inline with
# the article body on one line; the regex bounds the title at the closing paren
# of "제N조(제목)" — never at a space, so titles with internal spaces survive. The
# trailing ``(?=\s|$|\()`` rejects mid-text cross references like "제4조제1항...".
# Law-like documents often end with 부칙/별표/별지/서식 blocks after the last
# article. Treat those standalone titles as article-depth boundaries so they do
# not get swallowed by the last 조 chunk.
KLAW_CHAPTER_RE = re.compile(r"^제\s*\d+\s*장.*")
KLAW_SECTION_RE = re.compile(r"^제\s*\d+\s*절.*")
KLAW_ARTICLE_RE = re.compile(
    r"^(?:"
    r"제\s*\d+\s*조(?:의\s*\d+)?(?:\s*\([^)]*\))?(?=\s|$|\()"
    r"|부\s*칙(?:\s*<[^>]*>)?(?:\s*\[[^\]]+\])?"
    r"|\[\s*(?:별표|별지|서식)\s*[^\]]+\].*"
    r")"
)

# Decimal outline: "1." / "1.1." / "1.1.1." (proposals, reports).
DECIMAL_HEADING_PATTERNS = HeadingPatterns(
    heading=re.compile(r"^\d+\.\s"),
    subheading=re.compile(r"^\d+\.\d+\.\s"),
    sub_subheading=re.compile(r"^\d+\.\d+\.\d+\.\s"),
)


@dataclass(frozen=True)
class Preset:
    """A named heading scheme: the per-level patterns plus whether headings run
    inline with body text on one line (``inline``)."""

    patterns: HeadingPatterns
    inline: bool = False
    description: str = ""


# Registry of named heading schemes. Add a new scheme with one entry here.
HEADING_PRESETS: dict[str, Preset] = {
    "korean_law": Preset(
        HeadingPatterns(KLAW_CHAPTER_RE, KLAW_SECTION_RE, KLAW_ARTICLE_RE),
        inline=True,
        description="법령·규정 장/절/조 및 부칙·별표·별지·서식 (조·첨부 단위 청크)",
    ),
    "korean_law_chapter": Preset(
        HeadingPatterns(KLAW_CHAPTER_RE, None, None),
        inline=True,
        description="법령 장 단위 청크 (큰 단위)",
    ),
    "decimal": Preset(
        DECIMAL_HEADING_PATTERNS,
        inline=False,
        description="십진식 1./1.1./1.1.1. (제안서·보고서)",
    ),
    "korean_outline": Preset(
        DEFAULT_HEADING_PATTERNS,
        inline=False,
        description="한글 개요식 1./1)/가. (기본값)",
    ),
}


def _resolve_preset(preset: str | None) -> Preset | None:
    """Look up a named preset; raise ``ValueError`` on an unknown name."""

    if preset is None:
        return None
    try:
        return HEADING_PRESETS[preset]
    except KeyError as exc:
        known = ", ".join(sorted(HEADING_PRESETS))
        raise ValueError(f"Unknown heading preset {preset!r}. Known presets: {known}") from exc


def preset_inline(preset: str | None) -> bool:
    """Whether a named preset uses inline (header-with-body-on-one-line) headings."""

    resolved = _resolve_preset(preset)
    return resolved.inline if resolved else False


def build_heading_patterns(
    heading: str | None = None,
    subheading: str | None = None,
    sub_subheading: str | None = None,
    preset: str | None = None,
) -> HeadingPatterns:
    """Build :class:`HeadingPatterns` from optional regex strings.

    A ``preset`` (see :data:`HEADING_PRESETS`) supplies the per-level base rules;
    without one the ``1.`` / ``1)`` / ``가.`` defaults are used. An omitted level
    (``None``) keeps the base rule for that level; an explicit empty string
    (``""``) disables it. Raises ``ValueError`` on an invalid regex or an unknown
    preset name.
    """

    resolved = _resolve_preset(preset)
    base = resolved.patterns if resolved else DEFAULT_HEADING_PATTERNS

    def resolve(raw: str | None, default: re.Pattern | None) -> re.Pattern | None:
        if raw is None:
            return default
        if raw == "":
            return None  # explicitly disabled
        try:
            return re.compile(raw)
        except re.error as exc:
            raise ValueError(f"Invalid heading pattern {raw!r}: {exc}") from exc

    return HeadingPatterns(
        heading=resolve(heading, base.heading),
        subheading=resolve(subheading, base.subheading),
        sub_subheading=resolve(sub_subheading, base.sub_subheading),
    )


@dataclass
class SectionState:
    heading: str = ""
    subheading: str = ""
    sub_subheading: str = ""


def chunk_by_length(
    markdown: str,
    chunk_size: int,
    overlap_size: int,
    size_fn: SizeFn = count_chars,
) -> list[Chunk]:
    text = markdown.strip()
    if not text:
        return []

    _validate_overlap_values(chunk_size, overlap_size)

    # Table-aware: <table> blocks and pipe tables are never split mid-table.
    return [Chunk(content=piece) for piece in split_markdown(text, chunk_size, overlap_size, size_fn)]


def chunk_by_page(pages: list[str], overlap_size: int) -> list[Chunk]:
    if overlap_size < 0:
        raise ValueError("overlap_size must be greater than or equal to 0.")

    chunks: list[Chunk] = []
    previous_tail = ""
    for page in pages:
        page_text = page.strip()
        if not page_text:
            previous_tail = ""
            continue

        content = f"{previous_tail}{page_text}" if previous_tail else page_text
        chunks.append(Chunk(content=content))
        previous_tail = page_text[-overlap_size:] if overlap_size else ""

    return chunks


def chunk_by_pattern(
    markdown: str,
    max_size: int | None = None,
    overlap: int = 0,
    size_fn: SizeFn = count_chars,
    patterns: HeadingPatterns = DEFAULT_HEADING_PATTERNS,
    inline_headings: bool = False,
    max_heading_len: int | None = None,
) -> list[Chunk]:
    """Chunk by heading pattern; optionally secondary-split oversized sections.

    ``patterns`` decides what counts as each heading level (defaults to the
    ``1.`` / ``1)`` / ``가.`` convention; override per level or pass a preset for
    other schemes). A new chunk starts at every heading down to the deepest
    enabled level, which is derived from ``patterns`` (no separate granularity
    selector). ``inline_headings`` enables headers that share one line with the
    body text (Korean-law articles ``제N조(제목) 본문...``): the title is bounded
    by the closing paren and the rest of the line stays as body; a line with no
    paren title is kept whole in the body. ``max_heading_len`` enables
    best-effort whole-line heading detection on ``#``-less lines (HWP/HWPX) when
    ``inline_headings`` is off. When ``max_size`` is set, a section whose content
    exceeds it is split with the table-aware splitter, each sub-chunk keeping the
    heading metadata.
    """

    target_depth = _deepest_enabled_depth(patterns)
    state = SectionState()
    chunks: list[Chunk] = []
    current: Chunk | None = None
    buffer: list[str] = []

    def flush() -> None:
        nonlocal current, buffer
        if current is None:
            return
        content = "\n".join(line for line in buffer).strip()
        if max_size is not None and content and size_fn(content) > max_size:
            for piece in split_markdown(content, max_size, overlap, size_fn):
                chunks.append(
                    Chunk(
                        title=current.title,
                        sub_title=current.sub_title,
                        third_title=current.third_title,
                        content=piece,
                    )
                )
        else:
            current.content = content
            chunks.append(current)
        current = None
        buffer = []

    for line in markdown.splitlines():
        extracted = _extract_markdown_title(line, patterns, max_heading_len, inline_headings)
        if extracted is not None:
            title, remainder = extracted
            level = _classify_title(title, patterns)
        else:
            title, remainder, level = "", "", None

        if level is not None:
            _update_state(state, level, title)
            if level <= target_depth:
                flush()
                current = Chunk(
                    title=state.heading,
                    sub_title=state.subheading,
                    third_title=state.sub_subheading,
                    content="",
                )
                buffer = []
                if remainder:  # inline header: body shared the heading line
                    buffer.append(remainder)
                continue
            # Deeper heading than the chunk boundary: keep the full line in body.

        if current is None:
            current = Chunk(
                title=state.heading,
                sub_title=state.subheading,
                third_title=state.sub_subheading,
                content="",
            )
        buffer.append(line)

    flush()
    # Drop heading-only sections with no body (e.g. a parent heading whose text
    # lives entirely in its sub-sections); empty content is not useful for RAG.
    return [chunk for chunk in chunks if chunk.content]


def attach_images(chunks: list[Chunk], manifest: dict[str, ImageMeta]) -> list[Chunk]:
    """Attach image metadata to each chunk by matching ``![image](src)`` refs.

    Works for every chunking mode because image references are inline in the
    chunk content. References are de-duplicated while preserving order.
    """

    if not manifest:
        return chunks
    for chunk in chunks:
        srcs = list(dict.fromkeys(_IMAGE_REF_RE.findall(chunk.content)))
        chunk.images = [manifest[src] for src in srcs if src in manifest]
    return chunks


def _validate_overlap_values(chunk_size: int, overlap_size: int) -> None:
    if chunk_size <= 0:
        raise ValueError("chunk_size must be greater than 0.")
    if overlap_size < 0:
        raise ValueError("overlap_size must be greater than or equal to 0.")
    if overlap_size >= chunk_size:
        raise ValueError("overlap_size must be smaller than chunk_size.")


_TITLE_STRIP = " \t*`~_"


def _clean_title(title: str) -> str:
    """Strip surrounding inline markdown (backticks/bold) and whitespace.

    Some converters wrap heading text in code spans, e.g. ``## `1. 목적` ``;
    without this the level patterns never match.
    """

    return title.strip().strip(_TITLE_STRIP).strip()


def _deepest_enabled_depth(patterns: HeadingPatterns) -> int:
    """The finest level with an active (non-``None``) pattern — used as the chunk
    boundary depth. A level whose regex is enabled but never matches still counts
    (derivation is by pattern presence, not by matches)."""

    if patterns.sub_subheading is not None:
        return 3
    if patterns.subheading is not None:
        return 2
    if patterns.heading is not None:
        return 1
    raise ValueError("Pattern chunking needs at least one enabled heading level.")


def _match_heading_span(title: str, patterns: HeadingPatterns) -> int | None:
    """End offset of the first level pattern that matches ``title`` (start-anchored),
    or ``None``. The offset bounds the inline title span."""

    for pat in (patterns.heading, patterns.subheading, patterns.sub_subheading):
        if pat:
            match = pat.match(title)
            if match:
                return match.end()
    return None


def _extract_markdown_title(
    line: str,
    patterns: HeadingPatterns,
    max_heading_len: int | None = None,
    inline: bool = False,
) -> tuple[str, str] | None:
    """Return ``(title, remainder)`` for a heading line, else ``None``.

    ``remainder`` is the body text that shared the heading line (``""`` when the
    whole line is the title). For a ``#``-marked line the whole heading text is
    the title. With ``inline`` (no ``#``), a line whose start matches a level
    pattern is split: the title is bounded by the match (the closing paren of
    ``제N조(제목)`` for the law preset, never a space), the rest is the remainder.
    A matched line with no paren title is kept whole in the body (title is just
    the matched marker, e.g. ``제17조``) so nothing is lost. Without ``inline``,
    ``max_heading_len`` enables whole-line detection on ``#``-less lines.
    """

    match = MARKDOWN_HEADING_RE.match(line)
    if match:
        title = _clean_title(match.group("title"))
        return (title, "") if title else None

    cleaned = _clean_title(line)
    if not cleaned:
        return None

    if inline:
        end = _match_heading_span(cleaned, patterns)
        if end is None:
            return None
        title = cleaned[:end].strip()
        if not title:
            return None
        if end >= len(cleaned):
            remainder = ""  # whole line is the title (e.g. 장/절)
        elif ")" in title:
            remainder = cleaned[end:].strip()  # paren title → split off the body
        else:
            remainder = cleaned  # no paren title → keep the whole line as body
        return (title, remainder)

    if max_heading_len is not None and len(cleaned) <= max_heading_len:
        # No '#': best-effort whole-line detection for formats that don't emit
        # heading markers (HWP/HWPX). The length cap limits false positives from
        # numbered body lines, which are textually identical to headings.
        return (cleaned, "")
    return None


def _classify_title(title: str | None, patterns: HeadingPatterns) -> int | None:
    if not title:
        return None
    if patterns.heading and patterns.heading.match(title):
        return 1
    if patterns.subheading and patterns.subheading.match(title):
        return 2
    if patterns.sub_subheading and patterns.sub_subheading.match(title):
        return 3
    return None


def _update_state(state: SectionState, level: int, title: str) -> None:
    if level == 1:
        state.heading = title
        state.subheading = ""
        state.sub_subheading = ""
    elif level == 2:
        state.subheading = title
        state.sub_subheading = ""
    elif level == 3:
        state.sub_subheading = title
