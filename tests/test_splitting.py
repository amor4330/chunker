import pytest

from chunker.splitting import (
    count_chars,
    count_tokens_est,
    resolve_size_fn,
    segment_blocks,
    split_markdown,
)


def test_char_window_with_overlap_matches_legacy_behavior() -> None:
    # A single text block with no separators falls back to char windows with
    # overlap, reproducing the original chunk_by_length output.
    chunks = split_markdown("abcdefghijklmnopqrstuvwxyz", max_size=10, overlap=3)

    assert chunks == ["abcdefghij", "hijklmnopq", "opqrstuvwx", "vwxyz"]


def test_html_table_is_kept_atomic() -> None:
    table = "<table>\n<tr><th>a</th><th>b</th></tr>\n<tr><td>c</td><td>d</td></tr>\n</table>"
    markdown = f"intro text\n\n{table}\n\ntail text"

    chunks = split_markdown(markdown, max_size=40, overlap=0)

    # The table appears whole inside exactly one chunk, never split.
    assert any(table in chunk for chunk in chunks)
    assert all(("<table>" in c) == ("</table>" in c) for c in chunks)


def test_pipe_table_is_kept_atomic() -> None:
    table = "| a | b |\n| --- | --- |\n| c | d |"
    markdown = f"{table}\n\nsome following paragraph text here"

    chunks = split_markdown(markdown, max_size=20, overlap=0)

    assert any(table in chunk for chunk in chunks)


def test_oversized_html_table_splits_at_rows_repeating_header() -> None:
    rows = "\n".join(f"<tr><td>r{i}</td></tr>" for i in range(6))
    table = f"<table>\n<tr><th>H</th></tr>\n{rows}\n</table>"

    units = split_markdown(table, max_size=70, overlap=0)

    assert len(units) > 1
    # Header row repeated in every sub-table; each is a valid standalone table.
    assert all(u.startswith("<table>") and u.endswith("</table>") for u in units)
    assert all("<tr><th>H</th></tr>" in u for u in units)


def test_oversized_pipe_table_splits_at_rows_repeating_header() -> None:
    body = "\n".join(f"| v{i} |" for i in range(8))
    table = f"| h |\n| --- |\n{body}"

    units = split_markdown(table, max_size=25, overlap=0)

    assert len(units) > 1
    assert all(u.startswith("| h |\n| --- |") for u in units)


def test_segment_blocks_classifies_tables_and_text() -> None:
    markdown = "para one\n\n| a | b |\n| --- | --- |\n| c | d |\n\npara two"
    blocks = segment_blocks(markdown)

    kinds = [(b.is_table, b.text.split("\n", 1)[0]) for b in blocks]
    assert kinds == [(False, "para one"), (True, "| a | b |"), (False, "para two")]


def test_token_estimate_counts_hangul_higher_than_ascii() -> None:
    assert count_tokens_est("가나다") == 3
    assert count_tokens_est("abcd") == round(4 * 0.3)
    assert count_chars("abcd") == 4


def test_resolve_size_fn_maps_units() -> None:
    assert resolve_size_fn("chars") is count_chars
    assert resolve_size_fn("tokens") is count_tokens_est
    # tiktoken is optional; without it, requesting it must fail clearly (not crash).
    try:
        import tiktoken  # noqa: F401
    except ImportError:
        with pytest.raises(ValueError):
            resolve_size_fn("tiktoken")
