"""Kiểm thử Văn phòng Pixel 2D (không gọi LLM)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright
from streamlit.testing.v1 import AppTest

from pixel_office import load_demo_timeline, render_office_html, validate_timeline

BASE_DIR = Path(__file__).resolve().parent.parent
SHOTS_DIR = BASE_DIR / "pixel_office" / "_shots"
COMPILED_DIR = BASE_DIR / "pixel_office" / "assets" / "compiled"


def test_render_office_html_self_contained_and_validates_timeline() -> None:
    events = load_demo_timeline()
    html = render_office_html(events, options={"project_name": "chi-tieu", "theme": "green"})
    assert "<canvas" in html
    assert "http://" not in html.lower()
    assert "https://" not in html.lower()
    for prefix in ("gsk_", "AIza", "sk-or-v1-"):
        assert prefix not in html

    with pytest.raises(ValueError, match="danh sách"):
        validate_timeline("not-a-list")
    with pytest.raises(ValueError, match="ít nhất 1"):
        validate_timeline([])
    with pytest.raises(ValueError, match="stage"):
        validate_timeline([{"t": 0, "stage": "boss", "type": "stage_start", "message": "Hi", "requests": 0, "tokens": 0}])
    with pytest.raises(ValueError, match="type"):
        validate_timeline([{"t": 0, "stage": "pm", "type": "dance", "message": "Hi", "requests": 0, "tokens": 0}])
    with pytest.raises(ValueError, match="requests"):
        validate_timeline([{"t": 0, "stage": "pm", "type": "stage_start", "message": "Hi", "requests": -1, "tokens": 0}])


def test_pixel_office_playwright_canvas_no_hscroll_and_shots(tmp_path: Path) -> None:
    if not (COMPILED_DIR / "pm.png").exists():
        pytest.skip("Thiếu sprite trong pixel_office/assets/compiled/ (chế độ clone sạch) — bỏ qua test assets thật.")
    SHOTS_DIR.mkdir(parents=True, exist_ok=True)
    # Dung speed=2.0 de kich ban 31s chay xong trong ~16s
    html = render_office_html(
        load_demo_timeline(),
        options={"project_name": "demo-studio", "theme": "blue", "autoplay": True, "speed": 2.0},
    )
    html_file = tmp_path / "office.html"
    html_file.write_text(html, encoding="utf-8")

    console_errors: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            # 1. Kiem tra mobile 375px khong cuon ngang
            page_m = browser.new_page(viewport={"width": 375, "height": 812})
            page_m.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
            page_m.goto(html_file.as_uri(), wait_until="load")
            page_m.wait_for_timeout(300)
            hscroll_375 = page_m.evaluate("document.documentElement.scrollWidth > window.innerWidth")
            assert hscroll_375 is False, "Trang van phong bi cuon ngang o 375px"
            page_m.close()

            # 2. Kiem tra desktop 1280px: canvas khong trong, chup 6 moc thoi gian
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
            page.on("pageerror", lambda err: console_errors.append(str(err)))
            page.goto(html_file.as_uri(), wait_until="load")
            page.wait_for_timeout(300)

            hscroll_1280 = page.evaluate("document.documentElement.scrollWidth > window.innerWidth")
            assert hscroll_1280 is False, "Trang van phong bi cuon ngang o 1280px"

            non_bg_pixels = page.evaluate("""(() => {
                const c = document.getElementById('office-canvas');
                const ctx = c.getContext('2d');
                const d = ctx.getImageData(0, 0, c.width, c.height).data;
                const bgR = d[0], bgG = d[1], bgB = d[2];
                let diff = 0;
                for (let i = 0; i < d.length; i += 4) {
                    if (d[i] !== bgR || d[i+1] !== bgG || d[i+2] !== bgB) diff++;
                }
                return diff;
            })()""")
            assert non_bg_pixels > 5000, f"Canvas trong hoac qua it pixel ve: {non_bg_pixels}"

            # Moc 1: dau kich ban (t~0.3s)
            page.screenshot(path=str(SHOTS_DIR / "01_start.png"), full_page=False)

            # Moc 2: PM working (t~1.5s o speed 2x -> sim ~3s, hoac t~1.2s)
            page.wait_for_timeout(900)
            page.screenshot(path=str(SHOTS_DIR / "02_pm_working.png"), full_page=False)

            # Moc 3: chuyen giao sang Designer (sim ~3.5s -> t~1.8s)
            page.wait_for_timeout(700)
            page.screenshot(path=str(SHOTS_DIR / "03_handoff_designer.png"), full_page=False)

            # Moc 4: Dev working (sim ~11.5s -> t~5.8s)
            page.wait_for_timeout(4000)
            page.screenshot(path=str(SHOTS_DIR / "04_dev_working.png"), full_page=False)

            # Moc 5: Tester FAIL (sim ~19s -> t~9.5s)
            page.wait_for_timeout(3700)
            page.screenshot(path=str(SHOTS_DIR / "05_tester_fail.png"), full_page=False)

            # Moc 6: An mung cuoi (sim ~31.5s -> t~15.8s)
            page.wait_for_timeout(6300)
            page.screenshot(path=str(SHOTS_DIR / "06_celebration.png"), full_page=False)

            ps_cmd = (
                "Get-Process -Name chrome,chromium -ErrorAction SilentlyContinue | "
                "Measure-Object -Property WorkingSet64 -Sum | "
                "ForEach-Object { [math]::Round($_.Sum / 1MB, 1) }"
            )
            ram_res = subprocess.run(["powershell", "-NoProfile", "-Command", ps_cmd], capture_output=True, text=True)
            print("Chromium RAM MB during Pixel Office:", ram_res.stdout.strip())
        finally:
            browser.close()

    assert console_errors == [], f"Co loi console: {console_errors}"
    for fn in ("01_start.png", "02_pm_working.png", "03_handoff_designer.png", "04_dev_working.png", "05_tester_fail.png", "06_celebration.png"):
        assert (SHOTS_DIR / fn).exists(), f"Thieu anh {fn}"


def test_pixel_office_no_assets_fallback_playwright(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PIXEL_OFFICE_NO_ASSETS", "1")
    html = render_office_html(
        load_demo_timeline(),
        options={"project_name": "no-assets", "theme": "green", "autoplay": True, "speed": 2.0},
    )
    assert "đang dùng hình vẽ đơn giản (thiếu sprite)" in html
    assert "data:image/png;base64," not in html

    html_file = tmp_path / "office_fallback.html"
    html_file.write_text(html, encoding="utf-8")

    console_errors: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page_m = browser.new_page(viewport={"width": 375, "height": 812})
            page_m.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
            page_m.goto(html_file.as_uri(), wait_until="load")
            page_m.wait_for_timeout(300)
            assert page_m.evaluate("document.documentElement.scrollWidth > window.innerWidth") is False
            page_m.close()

            page = browser.new_page(viewport={"width": 1280, "height": 800})
            page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
            page.on("pageerror", lambda err: console_errors.append(str(err)))
            page.goto(html_file.as_uri(), wait_until="load")
            page.wait_for_timeout(400)
            assert page.evaluate("document.documentElement.scrollWidth > window.innerWidth") is False
            assert "đang dùng hình vẽ đơn giản (thiếu sprite)" in page.locator("#hud-fallback").inner_text()

            non_bg_pixels = page.evaluate("""(() => {
                const c = document.getElementById('office-canvas');
                const ctx = c.getContext('2d');
                const d = ctx.getImageData(0, 0, c.width, c.height).data;
                const bgR = d[0], bgG = d[1], bgB = d[2];
                let diff = 0;
                for (let i = 0; i < d.length; i += 4) {
                    if (d[i] !== bgR || d[i+1] !== bgG || d[i+2] !== bgB) diff++;
                }
                return diff;
            })()""")
            assert non_bg_pixels > 5000, f"Canvas fallback bị trống: {non_bg_pixels}"
        finally:
            browser.close()
    assert console_errors == [], f"Có lỗi console ở chế độ fallback: {console_errors}"


def test_app_pixel_office_tab_renders_cleanly() -> None:
    at = AppTest.from_file(str(BASE_DIR / "app.py"), default_timeout=15)
    at.run()
    assert not at.exception
    tab_labels = [t.label for t in at.tabs]
    assert "Văn phòng" in tab_labels
