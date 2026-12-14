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


def test_app_select_existing_smoke_clock_and_preview(tmp_path, monkeypatch) -> None:
    import app as app_mod
    import config

    fake_out = tmp_path / "output"
    smoke_dir = fake_out / "smoke-clock"
    smoke_dir.mkdir(parents=True)
    (smoke_dir / "spec.md").write_text("# Smoke Clock\n", encoding="utf-8")
    (smoke_dir / "style.css").write_text("body { color: #111; }\n", encoding="utf-8")
    (smoke_dir / "script.js").write_text("console.log('ok');\n", encoding="utf-8")
    (smoke_dir / "index.html").write_text(
        '<!doctype html><html><head><link rel="stylesheet" href="style.css"></head>'
        '<body><h1>Hello</h1><script src="script.js"></script></body></html>',
        encoding="utf-8",
    )

    monkeypatch.setattr(config, "OUTPUT_DIR", fake_out)
    monkeypatch.setattr(app_mod, "OUTPUT_DIR", fake_out)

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
