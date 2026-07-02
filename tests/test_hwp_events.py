"""Integration test for the direct event-walk HWP path (uses a real .hwp sample).

Skipped when no sample is present so the suite still runs elsewhere.
"""

import time
from pathlib import Path

import pytest

from chunker.hwp_md import convert_hwp_to_markdown

_SAMPLE = next(Path("tests").glob("*.hwp"), None)


@pytest.mark.skipif(_SAMPLE is None, reason="no .hwp sample present")
def test_event_walk_is_fast_and_preserves_tables_and_images() -> None:
    data = _SAMPLE.read_bytes()

    start = time.time()
    document = convert_hwp_to_markdown(data)
    elapsed = time.time() - start

    # Direct event walk runs in seconds; the XSLT fallback would take minutes.
    assert elapsed < 60
    assert "<table>" in document.markdown and "rowspan=" in document.markdown
    # Images are optional (not every document has them); validate any that exist.
    assert all(asset.data for asset in document.images)
    assert all(asset.media_type.startswith("image/") for asset in document.images)
