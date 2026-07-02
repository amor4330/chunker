import pytest

from chunker.chunking import (
    build_heading_patterns,
    chunk_by_length,
    chunk_by_page,
    chunk_by_pattern,
    preset_inline,
)


def test_chunk_by_length_uses_overlap() -> None:
    chunks = chunk_by_length("abcdefghijklmnopqrstuvwxyz", chunk_size=10, overlap_size=3)

    assert [chunk.content for chunk in chunks] == ["abcdefghij", "hijklmnopq", "opqrstuvwx", "vwxyz"]
    assert all(chunk.title == "" for chunk in chunks)


def test_chunk_by_page_uses_previous_page_tail() -> None:
    chunks = chunk_by_page(["abcdef", "ghijkl"], overlap_size=2)

    assert [chunk.content for chunk in chunks] == ["abcdef", "efghijkl"]


def test_chunk_by_pattern_ignores_markdown_heading_depth() -> None:
    markdown = "\n".join(
        [
            "# 1. 대제목",
            "intro",
            "### 1) 중제목",
            "middle",
            "## 가. 소제목",
            "detail",
            "#### 임의 제목",
            "plain heading content",
        ]
    )

    chunks = chunk_by_pattern(markdown)

    assert len(chunks) == 3
    assert chunks[0].title == "1. 대제목"
    assert chunks[0].content == "intro"
    assert chunks[1].sub_title == "1) 중제목"
    assert chunks[1].content == "middle"
    assert chunks[2].third_title == "가. 소제목"
    assert chunks[2].content == "detail\n#### 임의 제목\nplain heading content"


def test_pattern_depth_follows_deepest_enabled_level() -> None:
    # No granularity selector: the chunk boundary depth is the deepest enabled
    # level. Disabling levels makes the chunks coarser.
    markdown = "\n".join(
        [
            "# 1. 대제목",
            "a",
            "# 1) 중제목",
            "b",
            "# 가. 소제목",
            "c",
            "# 나. 소제목",
            "d",
        ]
    )

    # all three levels enabled -> cut at sub_subheading -> 4 chunks
    assert len(chunk_by_pattern(markdown)) == 4
    # disable sub_subheading -> deepest enabled is subheading -> 2 chunks
    no_sub_sub = build_heading_patterns(sub_subheading="")
    assert len(chunk_by_pattern(markdown, patterns=no_sub_sub)) == 2
    # only heading enabled -> 1 chunk
    only_heading = build_heading_patterns(subheading="", sub_subheading="")
    assert len(chunk_by_pattern(markdown, patterns=only_heading)) == 1


def test_pattern_secondary_split_keeps_heading_metadata() -> None:
    body = " ".join(f"word{i}" for i in range(60))
    markdown = f"# 1. 대제목\n{body}"

    chunks = chunk_by_pattern(markdown, max_size=50, overlap=0)

    assert len(chunks) > 1
    assert all(chunk.title == "1. 대제목" for chunk in chunks)
    assert all(len(chunk.content) <= 50 for chunk in chunks)


def test_pattern_without_max_size_keeps_section_whole() -> None:
    body = " ".join(f"word{i}" for i in range(60))
    markdown = f"# 1. 대제목\n{body}"

    chunks = chunk_by_pattern(markdown)

    assert len(chunks) == 1
    assert chunks[0].content == body


def test_custom_decimal_heading_patterns() -> None:
    markdown = "\n".join(
        ["# 1. 개요", "intro", "# 1.1. 목적", "purpose", "# 1.1.1. 세부", "detail"]
    )
    patterns = build_heading_patterns(
        heading=r"^\d+\.\s",
        subheading=r"^\d+\.\d+\.\s",
        sub_subheading=r"^\d+\.\d+\.\d+\.\s",
    )

    chunks = chunk_by_pattern(markdown, patterns=patterns)

    assert chunks[0].title == "1. 개요" and chunks[0].content == "intro"
    assert chunks[1].sub_title == "1.1. 목적" and chunks[1].content == "purpose"
    assert chunks[2].third_title == "1.1.1. 세부" and chunks[2].content == "detail"


def test_default_patterns_unchanged_when_not_overridden() -> None:
    markdown = "# 1. 대제목\nbody\n# 가. 소제목\nmore"

    chunks = chunk_by_pattern(markdown)

    assert chunks[0].title == "1. 대제목"
    assert chunks[1].third_title == "가. 소제목"


def test_build_heading_patterns_rejects_invalid_regex() -> None:
    with pytest.raises(ValueError):
        build_heading_patterns(heading=r"^(\d+")


def test_empty_pattern_disables_level() -> None:
    markdown = "# 1. 대제목\nbody\n# 가. 소제목\nmore"
    # "" disables sub_subheading; None keeps the default.
    patterns = build_heading_patterns(sub_subheading="")

    chunks = chunk_by_pattern(markdown, patterns=patterns)

    assert all(chunk.third_title == "" for chunk in chunks)
    assert any("가. 소제목" in chunk.content for chunk in chunks)  # stays in content


def test_backtick_wrapped_heading_is_detected() -> None:
    # pymupdf4llm wraps PDF headings in code spans; backticks must be stripped.
    markdown = "## `1. 목적`\n본문 내용입니다"

    chunks = chunk_by_pattern(markdown)

    assert chunks[0].title == "1. 목적"
    assert chunks[0].content == "본문 내용입니다"


def test_max_heading_len_enables_marker_less_detection() -> None:
    # No '#': headings only detected when max_heading_len is set, and long
    # numbered body lines stay in content.
    markdown = "\n".join(
        [
            "1. 사업개요",                                   # short -> heading
            "본문 문단",
            "1. 본 수행실적증명서의 실적은 수행이 완료된 실적이어야 한다",  # long -> body
        ]
    )

    without = chunk_by_pattern(markdown)
    assert without[0].title == "" and "1. 사업개요" in without[0].content

    with_knob = chunk_by_pattern(markdown, max_heading_len=20)
    assert with_knob[0].title == "1. 사업개요"
    assert "1. 본 수행실적증명서" in with_knob[0].content  # long line not a heading


def test_pattern_drops_empty_content_chunks() -> None:
    # Parent headings with no body of their own must not become empty chunks.
    markdown = "\n".join(["# 1. 대제목", "# 1) 중제목", "# 가. 소제목", "detail"])

    chunks = chunk_by_pattern(markdown)

    assert len(chunks) == 1
    assert chunks[0].title == "1. 대제목"
    assert chunks[0].sub_title == "1) 중제목"
    assert chunks[0].third_title == "가. 소제목"
    assert chunks[0].content == "detail"


def test_empty_markdown_returns_no_chunks() -> None:
    assert chunk_by_length("", chunk_size=1000, overlap_size=200) == []
    assert chunk_by_pattern("") == []


# --- Korean-law preset: inline heading extraction ---------------------------


def _klaw():
    return build_heading_patterns(preset="korean_law")


def test_inline_korean_law_chapter_and_article() -> None:
    markdown = "\n".join(
        [
            "제1장 총칙",
            "제1조(목적) 이 규정은 인사관리를 정한다.",
            "제2조(정의) 이 규정의 용어는 다음과 같다.",
        ]
    )

    chunks = chunk_by_pattern(markdown, patterns=_klaw(), inline_headings=True)

    assert len(chunks) == 2  # the chapter-only section is empty and dropped
    assert chunks[0].title == "제1장 총칙"
    assert chunks[0].third_title == "제1조(목적)"
    assert chunks[0].content == "이 규정은 인사관리를 정한다."
    assert chunks[1].title == "제1장 총칙"
    assert chunks[1].third_title == "제2조(정의)"
    assert chunks[1].content == "이 규정의 용어는 다음과 같다."


def test_inline_article_title_with_spaces_preserved() -> None:
    # The title is bounded by the closing paren, never a space, so a multi-word
    # title inside the parens survives intact.
    markdown = "제2조의2(직원의 구분) ① 간부 직원은 1급부터 3급까지를 말한다."

    chunks = chunk_by_pattern(markdown, patterns=_klaw(), inline_headings=True)

    assert len(chunks) == 1
    assert chunks[0].third_title == "제2조의2(직원의 구분)"
    assert chunks[0].content == "① 간부 직원은 1급부터 3급까지를 말한다."


def test_inline_no_paren_line_kept_whole_in_body() -> None:
    # A deletion stub has no paren title: keep the whole line in body, title is
    # just the article marker (nothing is cut at a space).
    markdown = "제17조 삭제 <1999. 8. 24.>"

    chunks = chunk_by_pattern(markdown, patterns=_klaw(), inline_headings=True)

    assert len(chunks) == 1
    assert chunks[0].third_title == "제17조"
    assert chunks[0].content == "제17조 삭제 <1999. 8. 24.>"


def test_inline_subitems_stay_in_body() -> None:
    # 항(①)/호(1.)/목(가.) are not headings under the law preset: they stay body.
    markdown = "\n".join(
        [
            "제3조(채용) 다음 각 호를 따른다.",
            "① 공개경쟁을 원칙으로 한다.",
            "1. 국가유공자",
            "가. 성폭력범죄",
        ]
    )

    chunks = chunk_by_pattern(markdown, patterns=_klaw(), inline_headings=True)

    assert len(chunks) == 1
    assert chunks[0].third_title == "제3조(채용)"
    for marker in ("① 공개경쟁", "1. 국가유공자", "가. 성폭력범죄"):
        assert marker in chunks[0].content


def test_inline_cross_reference_line_not_a_boundary() -> None:
    # "제4조제1항..." is a cross reference, not an article header.
    markdown = "\n".join(
        [
            "제3조(채용) 본문.",
            "제4조제1항에 따라 제한경쟁을 할 수 있다.",
        ]
    )

    chunks = chunk_by_pattern(markdown, patterns=_klaw(), inline_headings=True)

    assert len(chunks) == 1
    assert chunks[0].third_title == "제3조(채용)"
    assert "제4조제1항에 따라" in chunks[0].content


def test_inline_metadata_does_not_leak_across_articles() -> None:
    # A stub's metadata must not bleed into the next real article's chunk.
    markdown = "\n".join(
        [
            "제2장 채용",
            "제3조의2 삭제 <2013. 9. 11.>",
            "제4조(제한경쟁채용) 본문 내용이다.",
        ]
    )

    chunks = chunk_by_pattern(markdown, patterns=_klaw(), inline_headings=True)

    art4 = [c for c in chunks if c.third_title.startswith("제4조")]
    assert len(art4) == 1
    assert art4[0].third_title == "제4조(제한경쟁채용)"
    assert art4[0].title == "제2장 채용"
    assert "삭제" not in art4[0].content


def test_korean_law_supplements_split_from_last_article() -> None:
    markdown = "\n".join(
        [
            "제6장 보칙",
            "제37조(보칙) 이 규정 시행에 필요한 사항은 따로 정한다.",
            "부칙 <2026. 4. 24.>",
            "이 규정은 공포일부터 시행한다.",
            "[별표 1] 승진예정인원에 대한 승진추천범위",
            "표 내용",
            "[별지 제1호서식] 인사위원회 의결록",
            "서식 내용",
        ]
    )

    chunks = chunk_by_pattern(markdown, patterns=_klaw(), inline_headings=True)

    assert [chunk.third_title for chunk in chunks] == [
        "제37조(보칙)",
        "부칙 <2026. 4. 24.>",
        "[별표 1] 승진예정인원에 대한 승진추천범위",
        "[별지 제1호서식] 인사위원회 의결록",
    ]
    assert chunks[0].content == "이 규정 시행에 필요한 사항은 따로 정한다."
    assert chunks[1].content == "이 규정은 공포일부터 시행한다."
    assert chunks[2].content == "표 내용"
    assert chunks[3].content == "서식 내용"


def test_korean_law_appendix_references_stay_in_article_body() -> None:
    markdown = "\n".join(
        [
            "제37조(신고 및 처리) 임직원은 별지 제10호서식에 따라 신고하여야 한다.",
            "별지 제10호서식은 이 조에서 정한 절차에 따른다.",
        ]
    )

    chunks = chunk_by_pattern(markdown, patterns=_klaw(), inline_headings=True)

    assert len(chunks) == 1
    assert chunks[0].third_title == "제37조(신고 및 처리)"
    assert "별지 제10호서식은" in chunks[0].content


def test_korean_law_chapter_preset_chunks_per_chapter() -> None:
    markdown = "\n".join(
        [
            "제1장 총칙",
            "제1조(목적) 가.",
            "제2장 채용",
            "제3조(채용) 나.",
        ]
    )
    patterns = build_heading_patterns(preset="korean_law_chapter")

    chunks = chunk_by_pattern(markdown, patterns=patterns, inline_headings=True)

    assert len(chunks) == 2
    assert chunks[0].title == "제1장 총칙"
    assert "제1조(목적)" in chunks[0].content  # articles stay inside the chapter
    assert chunks[1].title == "제2장 채용"
    assert "제3조(채용)" in chunks[1].content


# --- preset registry --------------------------------------------------------


def test_preset_with_per_level_override() -> None:
    # The preset supplies the base; an explicit override wins, "" disables.
    patterns = build_heading_patterns(sub_subheading="", preset="korean_law")

    assert patterns.heading is not None  # 장 from preset
    assert patterns.subheading is not None  # 절 from preset
    assert patterns.sub_subheading is None  # 조 disabled by override


def test_unknown_preset_raises() -> None:
    with pytest.raises(ValueError):
        build_heading_patterns(preset="does_not_exist")


def test_preset_inline_flag() -> None:
    assert preset_inline("korean_law") is True
    assert preset_inline("korean_law_chapter") is True
    assert preset_inline("decimal") is False
    assert preset_inline(None) is False
