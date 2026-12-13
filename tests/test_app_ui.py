"""Kiem thu giao dien Streamlit (AppTest, khong goi LLM API that)."""

from __future__ import annotations

from pathlib import Path

from streamlit.testing.v1 import AppTest

from app import build_inlined_html_preview
from config import OUTPUT_DIR

APP_PATH = str(Path(__file__).resolve().parent.parent / "app.py")


def test_app_boots_and_shows_sidebar() -> None:
    at = AppTest.from_file(APP_PATH, default_timeout=15)
    at.run()

    assert not at.exception
    assert any("AI Software Studio" in t.value for t in at.title)
    sidebar_md = "\n".join(m.value for m in at.sidebar.markdown)
    assert "PM" in sidebar_md
    assert "Dev" in sidebar_md
    assert "direct" in sidebar_md


def test_app_select_existing_smoke_clock_and_preview() -> None:
    smoke_dir = OUTPUT_DIR / "smoke-clock"
    assert smoke_dir.exists(), "Can co output/smoke-clock tu smoke test Buoc 5"

    at = AppTest.from_file(APP_PATH, default_timeout=15)
    at.run()

    sb = at.sidebar.selectbox[0]
    assert "smoke-clock" in sb.options
    sb.select("smoke-clock").run()

    assert not at.exception
    subheaders = [s.value for s in at.subheader]
    assert any("smoke-clock" in s for s in subheaders)

    html_orig = (smoke_dir / "index.html").read_text(encoding="utf-8")
    inlined, warn = build_inlined_html_preview(smoke_dir)
    assert warn is None
    assert inlined is not None
    assert "<style>" in inlined
    assert "<script>" in inlined
    assert (smoke_dir / "index.html").read_text(encoding="utf-8") == html_orig
