"""Kiểm thử Văn phòng Pixel 2D (không gọi LLM)."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright
from streamlit.testing.v1 import AppTest

from pixel_office import LiveEventServer, load_demo_timeline, render_office_html, validate_timeline
from workflow import OfficeEventEmitter, run_studio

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
    assert any("Chạy thử" in b.label for b in at.button)


def test_emit_event_safety_threadsafe_and_run_end_on_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # 1. Khong ghi du lieu nhay cam, cat message <= 80 ky tu, loi ghi file khong crash
    em = OfficeEventEmitter(project_dir=tmp_path, run_id="r1", start_ts=time.perf_counter())
    ev = em.emit(
        "pm",
        "stage_start",
        "Key bi mat gsk_abcdefghijklmnopqrstuvwxyz123456 va noi dung rat dai " + ("x" * 100),
        requests=1,
        tokens=500,
    )
    assert ev is not None
    assert "gsk_abcdefghijklmnopqrstuvwxyz123456" not in ev["message"]
    assert len(ev["message"]) <= 80
    assert (tmp_path / "events.json").exists()

    # Loi ghi file khong lam crash
    monkeypatch.setattr(Path, "write_text", lambda *a, **kw: (_ for _ in ()).throw(OSError("disk full")))
    ev2 = em.emit("dev", "stage_start", "Dang chay Dev", requests=2, tokens=900)
    assert ev2 is not None
    monkeypatch.undo()

    # 2. Thread-safe khi nhieu thread cung emit
    em_ts = OfficeEventEmitter(project_dir=tmp_path, run_id="r2", start_ts=time.perf_counter())

    def _spam(tid: int) -> None:
        for i in range(15):
            em_ts.emit("dev", "stage_start", f"Thread {tid} step {i}", requests=i, tokens=i * 10)

    threads = [threading.Thread(target=_spam, args=(t,)) for t in range(6)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert len(em_ts.events) == 90
    parsed = validate_timeline(json.loads((tmp_path / "events.json").read_text(encoding="utf-8")))
    assert len(parsed) == 90

    # 3. run_end luon duoc phat ke ca khi workflow nem ngoai le
    import workflow as wf

    monkeypatch.setattr(wf, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(wf, "run_pm", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("boom_secret_AIza1234567890")))
    collected: list[dict] = []
    res = run_studio(
        request="lam trang web",
        project_name="err-proj",
        stages=["pm"],
        on_event=collected.append,
    )
    assert res.success is False
    assert collected[0]["type"] == "run_start"
    assert collected[-1]["type"] == "run_end"
    assert "AIza1234567890" not in json.dumps(collected, ensure_ascii=False)
    validated = validate_timeline(collected)
    assert validated[-1]["type"] == "run_end"

    # 4. LiveEventServer khong ro cong/thread sau stop()
    srv = LiveEventServer(run_id="srv1")
    port = srv.start()
    assert port > 0
    srv.push({"t": 0.1, "stage": "pm", "type": "stage_start", "message": "Hi", "requests": 1, "tokens": 10})
    assert len(srv.snapshot()) == 1
    srv.stop()


def test_streamlit_live_demo_playwright_and_shots(tmp_path: Path) -> None:
    SHOTS_DIR.mkdir(parents=True, exist_ok=True)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]

    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "streamlit",
            "run",
            str(BASE_DIR / "app.py"),
            "--server.headless",
            "true",
            "--server.port",
            str(port),
            "--browser.gatherUsageStats",
            "false",
        ],
        cwd=str(BASE_DIR),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        # Cho Streamlit san sang
        ready = False
        for _ in range(40):
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                    ready = True
                    break
            except OSError:
                time.sleep(0.35)
        assert ready, "Streamlit khong khoi dong kip"

        stages_seen: list[str] = []
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 860})
                page.goto(f"http://127.0.0.1:{port}", wait_until="domcontentloaded")
                page.get_by_role("button", name="Chạy thử (không tốn request)").wait_for(timeout=15000)
                page.get_by_role("tab", name="Văn phòng").click()
                page.wait_for_timeout(400)
                page.get_by_role("button", name="Chạy thử (không tốn request)").click()

                # Doi iframe live xuat hien va theo doi trang thai HUD
                deadline = time.time() + 65.0
                got_start = got_dev = got_fail = got_pass = False
                while time.time() < deadline and not (got_start and got_dev and got_fail and got_pass):
                    frame = next((f for f in page.frames if f != page.main_frame and f.locator("#hud-stage").count() > 0), None)
                    if frame is not None:
                        try:
                            hud_st = frame.locator("#hud-stage").inner_text(timeout=300)
                            st_line = frame.locator("#status-line").inner_text(timeout=300)
                            if hud_st not in stages_seen:
                                stages_seen.append(hud_st)
                            if not got_start and ("PM" in hud_st or "BẮT ĐẦU" in hud_st):
                                got_start = True
                                page.screenshot(path=str(SHOTS_DIR / "live_01_start.png"))
                            if not got_dev and "DEV" in hud_st:
                                got_dev = True
                                page.screenshot(path=str(SHOTS_DIR / "live_02_dev_working.png"))
                            if not got_fail and ("FAIL" in st_line or "báo Dev sửa" in st_line):
                                got_fail = True
                                page.screenshot(path=str(SHOTS_DIR / "live_03_tester_fail.png"))
                            if not got_pass and ("Hoàn tất" in st_line or "PASS" in st_line):
                                got_pass = True
                                page.screenshot(path=str(SHOTS_DIR / "live_04_celebration.png"))
                        except Exception:
                            pass
                    page.wait_for_timeout(250)

                assert got_start and got_dev and got_fail and got_pass, f"Thieu moc live: {stages_seen}"
                # Do tong RAM Streamlit + Chromium cua phien test nay
                ps_cmd = (
                    f"$pids = @({proc.pid}); "
                    "Get-CimInstance Win32_Process | Where-Object { $_.Name -match 'chrom|headless' } | ForEach-Object { $pids += $_.ProcessId }; "
                    "$sum = (Get-Process -Id $pids -ErrorAction SilentlyContinue | Measure-Object -Property WorkingSet64 -Sum).Sum; "
                    "[math]::Round($sum / 1MB, 1)"
                )
                ram_res = subprocess.run(["powershell", "-NoProfile", "-Command", ps_cmd], capture_output=True, text=True)
                print("Streamlit + Chromium RAM MB:", ram_res.stdout.strip())
            finally:
                browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


def test_live_server_security_cors_token_methods_and_sanitization() -> None:
    import http.client
    import threading
    from pixel_office import LiveEventServer

    before_threads = {t.ident for t in threading.enumerate()}
    srv = LiveEventServer(run_id="sec1")
    port = srv.start()
    try:
        assert srv._server is not None
        assert srv._server.server_address[0] == "127.0.0.1"
        assert port > 0
        assert len(srv.token) >= 16

        # Day su kien co truong thua va chuoi giong API key
        srv.push({
            "t": 0.2,
            "stage": "pm",
            "type": "stage_start",
            "message": "Loi key gsk_abcdefghijklmnopqrstuvwxyz123456 va AIzaSyDummyKey1234567890",
            "requests": 1,
            "tokens": 10,
            "spec": "BI MAT KHONG DUOC TRA",
            "code": "<html>secret</html>",
            "api_key": "gsk_secret",
        })

        # 1. Thieu / sai token -> 403
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
        conn.request("GET", "/events?since=0", headers={"Origin": "http://127.0.0.1:8501"})
        resp = conn.getresponse()
        resp.read()
        assert resp.status == 403
        assert resp.getheader("Access-Control-Allow-Origin") is None
        conn.close()

        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
        conn.request("GET", "/events?since=0&token=wrong_token", headers={"Origin": "http://127.0.0.1:8501"})
        resp = conn.getresponse()
        resp.read()
        assert resp.status == 403
        assert resp.getheader("Access-Control-Allow-Origin") is None
        conn.close()

        # 2. Origin la -> 403 va khong co CORS header
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
        conn.request("GET", f"/events?since=0&token={srv.token}", headers={"Origin": "https://evil.example.com"})
        resp = conn.getresponse()
        resp.read()
        assert resp.status == 403
        assert resp.getheader("Access-Control-Allow-Origin") is None
        conn.close()

        # 3. POST bi tu choi -> 405
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
        conn.request("POST", f"/events?since=0&token={srv.token}", body="{}", headers={"Origin": "http://127.0.0.1:8501"})
        resp = conn.getresponse()
        resp.read()
        assert resp.status == 405
        conn.close()

        # 4. Origin hop le + token hop le -> 200, CORS khong phai '*', khong lo key/spec/code
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
        conn.request("GET", f"/events?since=0&token={srv.token}", headers={"Origin": "http://127.0.0.1:8501"})
        resp = conn.getresponse()
        body = resp.read().decode("utf-8")
        assert resp.status == 200
        assert resp.getheader("Access-Control-Allow-Origin") == "http://127.0.0.1:8501"
        assert resp.getheader("Access-Control-Allow-Origin") != "*"
        conn.close()

        data = json.loads(body)
        assert len(data["events"]) == 1
        ev = data["events"][0]
        assert "spec" not in ev and "code" not in ev and "api_key" not in ev
        assert "gsk_" not in body and "AIza" not in body
    finally:
        srv.stop()

    after_threads = {t.ident for t in threading.enumerate()}
    assert after_threads == before_threads or not any(
        t.name == "pixel-office-live" and t.is_alive() for t in threading.enumerate()
    )


def test_live_server_singleton_across_5_reruns() -> None:
    import threading
    import streamlit as st
    from streamlit.testing.v1 import AppTest
    import app as app_mod

    st.cache_resource.clear()
    at = AppTest.from_file(str(BASE_DIR / "app.py"), default_timeout=15)
    ports: list[int] = []
    thread_counts: list[int] = []

    for i in range(5):
        if i > 0 and at.text_input:
            at.text_input[0].set_value(f"proj-{i}")
        at.run()
        assert not at.exception
        srv = app_mod._get_singleton_live_server()
        ports.append(srv.port)
        alive_threads = [t for t in threading.enumerate() if t.name == "pixel-office-live" and t.is_alive()]
        thread_counts.append(len(alive_threads))

    assert len(set(ports)) == 1 and ports[0] > 0, f"Ky vong 1 cong duy nhat, nhan duoc: {ports}"
    assert all(c == 1 for c in thread_counts), f"Ky vong 1 thread server, nhan duoc: {thread_counts}"
    print(f"Singleton 5 reruns: port={ports[0]}, threads={thread_counts}")


def test_single_stage_rerun_emits_only_selected_stage_events(tmp_path: Path, monkeypatch) -> None:
    import config
    import workflow
    from pixel_office import render_office_html

    fake_out = tmp_path / "output"
    proj = fake_out / "chi-tieu-bug"
    proj.mkdir(parents=True)
    (proj / "spec.md").write_text(
        "# Spec\n## Mục tiêu\nApp\n## Tính năng\n- Test\n## Yêu cầu giao diện\n- Don gian\n"
        "## Giao diện bắt buộc\n### Phần tử tĩnh\n- `#app`: khung\n"
        "## Tiêu chí nghiệm thu\n- [ ] Co khung {check: contract_ids_present}\n",
        encoding="utf-8",
    )
    (proj / "index.html").write_text(
        '<!doctype html><html><body><div id="app"></div><img src="https://evil.example.com/a.png"></body></html>',
        encoding="utf-8",
    )
    (proj / "style.css").write_text("body { margin: 0; }\n", encoding="utf-8")

    monkeypatch.setattr(config, "OUTPUT_DIR", fake_out)
    monkeypatch.setattr(workflow, "OUTPUT_DIR", fake_out)
    monkeypatch.setenv("TESTER_USE_BROWSER", "false")

    seen_tester: list[dict] = []
    res_tester = workflow.run_studio(
        request="",
        project_name="chi-tieu-bug",
        stages=["tester"],
        reuse_existing=True,
        on_event=seen_tester.append,
    )
    assert res_tester.llm_request_count == 0
    assert res_tester.tester_verdicts == ["FAIL"]
    types_tester = [(e["type"], e["stage"]) for e in seen_tester]
    assert types_tester == [
        ("run_start", "all"),
        ("stage_start", "tester"),
        ("tester_fail", "tester"),
        ("run_end", "all"),
    ]
    assert (proj / "events.json").exists()
    html = render_office_html(seen_tester, options={"project_name": "chi-tieu-bug"})
    assert "Tester" in html

    # Chay rieng stage Dev (mock LLM) -> chi phat su kien cua Dev
    monkeypatch.setattr(
        workflow,
        "_call_direct_llm",
        lambda agent, prompt, label, on_log, budget_state=None: (
            "=== FILE: index.html ===\n<!doctype html><html><body><div id=\"app\">OK</div></body></html>\n=== END FILE ===\n"
            "=== FILE: style.css ===\nbody { margin: 0; }\n=== END FILE ===\n"
        ),
    )
    from types import SimpleNamespace
    monkeypatch.setattr(
        workflow,
        "create_dev_agent",
        lambda project_dir, model_name=None: SimpleNamespace(llm=SimpleNamespace(model="mock-dev")),
    )
    seen_dev: list[dict] = []
    res_dev = workflow.run_studio(
        request="sua loi",
        project_name="chi-tieu-bug",
        stages=["dev"],
        reuse_existing=True,
        on_event=seen_dev.append,
    )
    assert res_dev.success is True
    assert [(e["type"], e["stage"]) for e in seen_dev] == [
        ("run_start", "all"),
        ("stage_start", "dev"),
        ("stage_end", "dev"),
        ("run_end", "all"),
    ]


def test_tab_switch_and_f5_reload_mid_run() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]

    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "streamlit",
            "run",
            str(BASE_DIR / "app.py"),
            "--server.headless",
            "true",
            "--server.port",
            str(port),
            "--browser.gatherUsageStats",
            "false",
        ],
        cwd=str(BASE_DIR),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        ready = False
        for _ in range(40):
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                    ready = True
                    break
            except OSError:
                time.sleep(0.35)
        assert ready, "Streamlit khong khoi dong kip"

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 860})
                page.goto(f"http://127.0.0.1:{port}", wait_until="domcontentloaded")
                page.get_by_role("button", name="Chạy thử (không tốn request)").wait_for(timeout=15000)
                page.get_by_role("tab", name="Văn phòng").click()
                page.wait_for_timeout(400)
                page.get_by_role("button", name="Chạy thử (không tốn request)").click()

                # Doi den luc qua PM (DESIGNER hoac DEV)
                stage_before_switch = ""
                deadline = time.time() + 15.0
                while time.time() < deadline:
                    frame = next((f for f in page.frames if f != page.main_frame and f.locator("#hud-stage").count() > 0), None)
                    if frame is not None:
                        try:
                            hud_st = frame.locator("#hud-stage").inner_text(timeout=300)
                            if "DESIGNER" in hud_st or "DEV" in hud_st:
                                stage_before_switch = hud_st
                                break
                        except Exception:
                            pass
                    page.wait_for_timeout(200)
                assert stage_before_switch, "Khong dat moc DESIGNER/DEV truoc khi chuyen tab"

                # Doi tab sang "San pham" roi quay lai "Van phong"
                page.get_by_role("tab", name="Sản phẩm").click()
                page.wait_for_timeout(900)
                page.get_by_role("tab", name="Văn phòng").click()
                page.wait_for_timeout(400)

                frame = next((f for f in page.frames if f != page.main_frame and f.locator("#hud-stage").count() > 0), None)
                assert frame is not None
                stage_after_switch = frame.locator("#hud-stage").inner_text(timeout=1000)
                req_after_switch = frame.locator("#hud-stats").inner_text(timeout=1000)
                # Khong bi reset ve PM hay REQ: 0, va tiep tuc chay toi TESTER/PASS
                assert "PM" not in stage_after_switch and "REQ: 0 |" not in req_after_switch

                reached_later = False
                deadline2 = time.time() + 65.0
                while time.time() < deadline2:
                    try:
                        st_line = frame.locator("#status-line").inner_text(timeout=300)
                        hud_now = frame.locator("#hud-stage").inner_text(timeout=300)
                        if "TESTER" in hud_now or "RẢNH" in hud_now or "Lượt gần nhất" in st_line or "PASS" in st_line:
                            reached_later = True
                            break
                    except Exception:
                        pass
                    page.wait_for_timeout(250)
                assert reached_later, "Van phong bi dung yen sau khi chuyen tab"

                # Test F5 reload giua luot chay de ghi nhan hanh vi hien tai
                page.get_by_role("button", name="Chạy thử (không tốn request)").click()
                deadline3 = time.time() + 12.0
                while time.time() < deadline3:
                    f2 = next((f for f in page.frames if f != page.main_frame and f.locator("#hud-stage").count() > 0), None)
                    if f2 is not None:
                        try:
                            if "DEV" in f2.locator("#hud-stage").inner_text(timeout=300):
                                break
                        except Exception:
                            pass
                    page.wait_for_timeout(200)

                page.reload(wait_until="domcontentloaded")
                page.wait_for_timeout(1200)
                page.get_by_role("tab", name="Văn phòng").click()
                page.wait_for_timeout(500)
                f_after_f5 = next((f for f in page.frames if f != page.main_frame and f.locator("#hud-stage").count() > 0), None)
                assert f_after_f5 is not None
                hud_f5 = f_after_f5.locator("#hud-stage").inner_text(timeout=1000)
                metrics_f5 = f_after_f5.locator("#hud-stats").inner_text(timeout=1000)
                print(f"Tab switch OK: before={stage_before_switch}, after={stage_after_switch} ({req_after_switch})")
                print(f"After F5 reload: hud={hud_f5}, metrics={metrics_f5}")
            finally:
                browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


def test_workflow_event_mapping_4_scenarios_with_shots(tmp_path: Path, monkeypatch) -> None:
    from types import SimpleNamespace
    import config
    import workflow
    from config import LLMExecutionError
    from pixel_office import render_office_html

    SHOTS_DIR.mkdir(parents=True, exist_ok=True)
    fake_out = tmp_path / "output"
    monkeypatch.setattr(config, "OUTPUT_DIR", fake_out)
    monkeypatch.setattr(workflow, "OUTPUT_DIR", fake_out)
    monkeypatch.setenv("TESTER_USE_BROWSER", "false")

    valid_spec = (
        "# Spec\n"
        "## Mục tiêu\nTrang test\n"
        "## Tính năng\n- Hien thi khung\n"
        "## Yêu cầu giao diện\n- Gon gang\n"
        "## Giao diện bắt buộc\n### Phần tử tĩnh\n- `#app`: khung chinh\n"
        "## Tiêu chí nghiệm thu\n- [ ] Co khung {check: contract_ids_present}\n"
    )
    valid_designer = '{"theme": "green", "accent": null, "lý_do": "tai chinh"}'
    valid_dev = (
        "=== FILE: index.html ===\n"
        '<!doctype html><html><head><link rel="stylesheet" href="vendor-pico.css">'
        '<link rel="stylesheet" href="theme-base.css"><link rel="stylesheet" href="design.css">'
        '<link rel="stylesheet" href="style.css"></head><body><main><div id="app">OK</div></main></body></html>\n'
        "=== END FILE ===\n"
        "=== FILE: style.css ===\n#app { padding: 1rem; }\n=== END FILE ===\n"
    )
    buggy_dev = (
        "=== FILE: index.html ===\n"
        '<!doctype html><html><head><link rel="stylesheet" href="vendor-pico.css">'
        '<link rel="stylesheet" href="theme-base.css"><link rel="stylesheet" href="design.css">'
        '<link rel="stylesheet" href="style.css"></head><body><main><div id="wrong">OK</div></main></body></html>\n'
        "=== END FILE ===\n"
        "=== FILE: style.css ===\n#app { padding: 1rem; }\n=== END FILE ===\n"
    )

    monkeypatch.setattr(workflow, "create_pm_agent", lambda pd, model_name=None: SimpleNamespace(llm=SimpleNamespace(model="mock-pm")))
    monkeypatch.setattr(workflow, "create_designer_agent", lambda pd, model_name=None: SimpleNamespace(llm=SimpleNamespace(model="mock-des")))
    monkeypatch.setattr(workflow, "create_dev_agent", lambda pd, model_name=None: SimpleNamespace(llm=SimpleNamespace(model="mock-dev")))

    def _run_scenario(name: str, dev_mode: str, max_reqs: int = 20) -> tuple[object, list[dict]]:
        monkeypatch.setattr(workflow, "MAX_REQUESTS_PER_RUN", max_reqs)
        dev_calls = {"n": 0}

        def _fake_llm(agent, prompt, label, on_log, budget_state=None):
            if label == "PM":
                return valid_spec
            if label == "Designer":
                return valid_designer
            if label == "Dev":
                dev_calls["n"] += 1
                if dev_mode == "quota_error":
                    raise LLMExecutionError("Het quota ngay cua model mock-dev")
                if dev_mode == "fail_then_pass" and dev_calls["n"] == 1:
                    return buggy_dev
                return valid_dev
            raise AssertionError(f"Unexpected label {label}")

        monkeypatch.setattr(workflow, "_call_direct_llm", _fake_llm)
        ev_list: list[dict] = []
        res = workflow.run_studio(
            request="Lam trang test",
            project_name=name,
            on_event=ev_list.append,
        )
        return res, ev_list

    # (a) PASS ngay vong dau
    res_a, ev_a = _run_scenario("sc-a-pass", "pass")
    assert res_a.success is True and res_a.final_status == "PASS"
    assert [e["stage"] for e in ev_a if e["type"] == "stage_start"] == ["pm", "designer", "dev", "tester"]
    assert ev_a[-1]["type"] == "run_end" and ev_a[-1]["final_status"] == "PASS"

    # (b) Tester FAIL -> Dev sua -> PASS
    res_b, ev_b = _run_scenario("sc-b-fix", "fail_then_pass")
    assert res_b.success is True and res_b.fix_rounds == 1
    assert any(e["type"] == "tester_fail" for e in ev_b)
    assert any(e["type"] == "fix_round" and e["fix_round"] == 1 for e in ev_b)
    assert any(e["type"] == "tester_pass" and e["fix_round"] == 1 for e in ev_b)
    assert ev_b[-1]["type"] == "run_end" and ev_b[-1]["final_status"] == "PASS"

    # (c) Dev loi quota giua chung
    res_c, ev_c = _run_scenario("sc-c-quota", "quota_error")
    assert res_c.success is False
    assert ev_c[-1]["type"] == "run_end" and ev_c[-1]["final_status"] == "lỗi hệ thống"

    # (d) Vuot MAX_REQUESTS_PER_RUN
    res_d, ev_d = _run_scenario("sc-d-limit", "pass", max_reqs=2)
    assert res_d.success is False
    assert ev_d[-1]["type"] == "run_end" and ev_d[-1]["final_status"] == "dừng vì giới hạn request"

    scenarios = [
        ("a_pass_r1", res_a, ev_a, "map_a_pass_r1.png"),
        ("b_fix_pass", res_b, ev_b, "map_b_fix_pass.png"),
        ("c_quota_error", res_c, ev_c, "map_c_quota_error.png"),
        ("d_max_requests", res_d, ev_d, "map_d_max_requests.png"),
    ]
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            for sc_name, sc_res, sc_ev, shot_name in scenarios:
                print(f"\n=== Scenario {sc_name} (final_status={sc_res.final_status}) ===")
                for idx, e in enumerate(sc_ev):
                    print(
                        f"  {idx+1}. type={e['type']} stage={e['stage']} "
                        f"fix_round={e.get('fix_round')} req={e.get('requests')} tok={e.get('tokens')} "
                        f"msg={str(e.get('message',''))[:45]}"
                    )
                html = render_office_html(
                    sc_ev,
                    options={
                        "project_name": sc_res.project_name,
                        "theme": (sc_res.designer_theme or {}).get("theme", "blue"),
                        "autoplay": True,
                        "resume": True,
                    },
                )
                hp = tmp_path / f"{sc_name}.html"
                hp.write_text(html, encoding="utf-8")
                page = browser.new_page(viewport={"width": 1280, "height": 860})
                page.goto(hp.as_uri(), wait_until="load")
                page.wait_for_timeout(450)
                hud_st = page.locator("#hud-stage").inner_text()
                hud_stats = page.locator("#hud-stats").inner_text()
                st_line = page.locator("#status-line").inner_text()
                bubbles = page.locator(".bubble").all_inner_texts()
                print(f"  Office HUD: {hud_st} | {hud_stats} | status='{st_line}' | bubbles={bubbles}")
                page.screenshot(path=str(SHOTS_DIR / shot_name))
                page.close()
        finally:
            browser.close()


def test_chatter_bank_and_seeded_director() -> None:
    import random
    import pytest
    from pixel_office import (
        format_chatter_line,
        generate_chatter_exchange,
        load_chatter_bank,
        render_office_html,
        validate_chatter_bank,
    )

    bank = load_chatter_bank()
    assert len(bank["contexts"]) >= 6
    assert len(bank["pairs"]) >= 6
    for ctx in ("startup", "idle_general", "after_pass_r1", "after_fix_pass", "after_quota_error", "after_request_limit"):
        lines = generate_chatter_exchange("pm", "dev", context=ctx, fix_round=2, requests=5, rng=random.Random(123))
        assert 2 <= len(lines) <= 4
        for spk, txt in lines:
            assert spk in ("pm", "dev")
            assert 1 <= len(txt) <= 40

    assert len(format_chatter_line("Sửa {fix_round} vòng, {requests} req!", fix_round=3, requests=12)) <= 40
    with pytest.raises(ValueError):
        validate_chatter_bank({"contexts": {"startup": ["bad {spec_text}"]}, "pairs": {}})

    h1 = render_office_html([], options={"mode": "ambient", "seed": 2026, "ambient_scale": 0.15})
    h2 = render_office_html([], options={"mode": "ambient", "seed": 2026, "ambient_scale": 0.15})
    assert h1 == h2
    assert "SỐNG TỰ NHIÊN" in h1


def test_living_office_ambient_conversations_and_perf_playwright(tmp_path: Path) -> None:
    from pixel_office import render_office_html

    SHOTS_DIR.mkdir(parents=True, exist_ok=True)
    html = render_office_html([], options={"mode": "ambient", "seed": 42, "ambient_scale": 0.12, "speed": 2.0})
    hp = tmp_path / "ambient.html"
    hp.write_text(html, encoding="utf-8")

    html_no_assets = render_office_html([], options={"mode": "ambient", "seed": 42, "ambient_scale": 0.12, "use_assets": False})
    hp_na = tmp_path / "ambient_no_assets.html"
    hp_na.write_text(html_no_assets, encoding="utf-8")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            # 1. Desktop 1280px: di chuyen, hoi thoai 2 bong bong, khong loi console, khong cuon ngang, do RAM
            page = browser.new_page(viewport={"width": 1280, "height": 860})
            errors: list[str] = []
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(hp.as_uri(), wait_until="load")
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")

            init_pos = page.evaluate(
                "() => Array.from(document.querySelectorAll('.agent-tag')).map(el => el.style.left + ',' + el.style.top)"
            )
            seen_bubbles: list[str] = []
            moved = False
            shot_roam = False
            shot_convo = False
            deadline = time.time() + 12.0
            while time.time() < deadline and (not moved or len(seen_bubbles) < 2):
                cur_pos = page.evaluate(
                    "() => Array.from(document.querySelectorAll('.agent-tag')).map(el => el.style.left + ',' + el.style.top)"
                )
                if cur_pos != init_pos:
                    moved = True
                    if not shot_roam:
                        page.screenshot(path=str(SHOTS_DIR / "ambient_roam.png"))
                        shot_roam = True
                for b in page.locator(".bubble:visible").all_inner_texts():
                    if b and b not in seen_bubbles and "..." not in b:
                        assert len(b) <= 40, f"Bong bong qua dai: {b!r}"
                        seen_bubbles.append(b)
                        if not shot_convo:
                            page.screenshot(path=str(SHOTS_DIR / "ambient_convo.png"))
                            shot_convo = True
                page.wait_for_timeout(150)

            assert moved, "Nhan vat khong di chuyen khoi vi tri ban dau o che do tu nhien"
            assert len(seen_bubbles) >= 2, f"Chua thay cuoc tro chuyen >= 2 bong bong: {seen_bubbles}"

            # Kiem tra nut tat Hoi thoai / Di lai tu nhien
            page.locator("#btn-toggle-chatter").click()
            assert page.locator("#btn-toggle-chatter").get_attribute("aria-pressed") == "false"
            page.locator("#btn-toggle-roam").click()
            assert page.locator("#btn-toggle-roam").get_attribute("aria-pressed") == "false"

            # Kiem tra tab an (document.hidden = true): vi tri khong doi khi tab an
            page.locator("#btn-toggle-roam").click()
            page.evaluate("Object.defineProperty(document, 'hidden', { configurable: true, get: () => true }); document.dispatchEvent(new Event('visibilitychange'));")
            pos_hidden_1 = page.evaluate("() => Array.from(document.querySelectorAll('.agent-tag')).map(el => el.style.left + ',' + el.style.top)")
            page.wait_for_timeout(400)
            pos_hidden_2 = page.evaluate("() => Array.from(document.querySelectorAll('.agent-tag')).map(el => el.style.left + ',' + el.style.top)")
            assert pos_hidden_1 == pos_hidden_2, "Trang van cap nhat khi document.hidden = true"

            assert not errors, f"Loi console: {errors}"
            page.close()

            # 2. Mobile 375px + che do fillRect (thieu sprite)
            p_mob = browser.new_page(viewport={"width": 375, "height": 760})
            p_mob.goto(hp_na.as_uri(), wait_until="load")
            p_mob.wait_for_timeout(500)
            assert p_mob.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            assert "đang dùng hình vẽ đơn giản" in p_mob.content()
            p_mob.close()
        finally:
            browser.close()


def test_streamlit_new_layout_rerun_stability_and_shots() -> None:
    SHOTS_DIR.mkdir(parents=True, exist_ok=True)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]

    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "streamlit",
            "run",
            str(BASE_DIR / "app.py"),
            "--server.headless",
            "true",
            "--server.port",
            str(port),
            "--browser.gatherUsageStats",
            "false",
        ],
        cwd=str(BASE_DIR),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        ready = False
        for _ in range(40):
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                    ready = True
                    break
            except OSError:
                time.sleep(0.35)
        assert ready, "Streamlit khong khoi dong kip"

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 860})
                errors: list[str] = []
                page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
                page.goto(f"http://127.0.0.1:{port}", wait_until="domcontentloaded")
                frame = None
                for _ in range(30):
                    if page.get_by_text("Giao việc", exact=True).is_visible():
                        frame = next((f for f in page.frames if f != page.main_frame and f.locator("#hud-mode").count() > 0), None)
                        if frame is not None:
                            break
                    page.wait_for_timeout(250)

                # Tab dau tien la Van phong + Giao viec + che do SONG TU NHIEN
                assert page.get_by_role("tab", name="Văn phòng").get_attribute("aria-selected") == "true"
                assert page.get_by_text("Giao việc", exact=True).is_visible()
                assert frame is not None
                assert "SỐNG TỰ NHIÊN" in frame.locator("#hud-mode").inner_text()

                # Danh dau bien JS ben trong iframe de kiem chung iframe KHONG bi dung lai khi rerun
                frame.evaluate("window.__LIVE_KEEP = 'still_alive'")
                page.get_by_placeholder("vi-du-gioi-thieu-llm").fill("test-rerun-1")
                page.wait_for_timeout(350)
                page.get_by_placeholder("vi-du-gioi-thieu-llm").fill("test-rerun-2")
                page.wait_for_timeout(350)
                assert frame.evaluate("window.__LIVE_KEEP") == "still_alive", "Iframe bi dung lai khi Streamlit rerun!"

                # Bam Chay thu (khong ton request) -> chup giua luot & sau luot
                page.get_by_role("button", name="Chạy thử (không tốn request)").click()
                got_mid = False
                got_post = False
                deadline = time.time() + 65.0
                while time.time() < deadline and not got_post:
                    try:
                        mode_txt = frame.locator("#hud-mode").inner_text(timeout=300)
                        st_txt = frame.locator("#status-line").inner_text(timeout=300)
                        if not got_mid and "KỊCH BẢN MẪU" in mode_txt and "DEV" in frame.locator("#hud-stage").inner_text(timeout=300):
                            got_mid = True
                            page.screenshot(path=str(SHOTS_DIR / "live_mid_run.png"))
                        if "Lượt gần nhất:" in st_txt:
                            got_post = True
                            page.screenshot(path=str(SHOTS_DIR / "live_post_run.png"))
                            break
                    except Exception:
                        pass
                    page.wait_for_timeout(250)
                assert got_mid and got_post, f"Thieu moc mid={got_mid} post={got_post}"

                # Sang tab San pham va chup anh
                page.get_by_role("tab", name="Sản phẩm").click()
                page.wait_for_timeout(500)
                page.screenshot(path=str(SHOTS_DIR / "tab_san_pham.png"))
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")

                # Kiem tra 375px khong cuon ngang
                page.set_viewport_size({"width": 375, "height": 800})
                page.get_by_role("tab", name="Văn phòng").click()
                page.wait_for_timeout(400)
                assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                assert not errors, f"Console errors: {errors}"
            finally:
                browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


def test_collision_60s_ambient_zero_violations_and_shots(tmp_path: Path) -> None:
    from pixel_office import render_office_html

    SHOTS_DIR.mkdir(parents=True, exist_ok=True)
    html = render_office_html([], options={"mode": "ambient", "seed": 42, "ambient_scale": 0.12, "speed": 2.0})
    hp = tmp_path / "col_60s.html"
    hp.write_text(html, encoding="utf-8")

    violations: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 860})
            page.goto(hp.as_uri(), wait_until="load")
            page.wait_for_timeout(400)

            shot_aisle = False
            start_t = time.time()
            # 10s thuc te x speed 2.0 + ambient_scale 0.12 tuong duong > 60s mo phong song tu nhien
            while time.time() - start_t < 9.5:
                ags = page.evaluate("() => window.__OFFICE_DEBUG.getAgents()")
                for a in ags:
                    if a["seatPhase"] == "none" and a["collides"] is not None:
                        violations.append(f"{a['id']} collides {a['collides']} at ({a['px']},{a['py']})")
                # Kiem tra 2 nhan vat dang di/dung ngoai ghe khong chong hop chan
                free_ags = [a for a in ags if a["seatPhase"] == "none"]
                for i in range(len(free_ags)):
                    for j in range(i + 1, len(free_ags)):
                        ax1, ay1, ax2, ay2 = free_ags[i]["footbox"]
                        bx1, by1, bx2, by2 = free_ags[j]["footbox"]
                        if ax1 < bx2 and ax2 > bx1 and ay1 < by2 and ay2 > by1:
                            violations.append(f"overlap {free_ags[i]['id']}-{free_ags[j]['id']}")
                if not shot_aisle and any(a["status"] == "walking" for a in ags):
                    page.screenshot(path=str(SHOTS_DIR / "after_aisle_walk.png"))
                    shot_aisle = True
                page.wait_for_timeout(120)

            print(f"Collision violations over accelerated 60s sim: {len(violations)}")
            assert len(violations) == 0, f"Vi pham va cham: {violations[:5]}"
        finally:
            browser.close()


def test_seated_zorder_pixel_check_and_shots(tmp_path: Path) -> None:
    from pixel_office import render_office_html

    SHOTS_DIR.mkdir(parents=True, exist_ok=True)
    ev_desks = [
        {"t": 0.0, "stage": "all", "type": "run_start", "message": "Desks", "requests": 0, "tokens": 0},
        {"t": 0.1, "stage": "pm", "type": "stage_start", "message": "PM", "requests": 1, "tokens": 100},
        {"t": 0.2, "stage": "designer", "type": "stage_start", "message": "Des", "requests": 2, "tokens": 200},
        {"t": 0.3, "stage": "dev", "type": "stage_start", "message": "Dev", "requests": 3, "tokens": 300},
        {"t": 0.4, "stage": "tester", "type": "stage_start", "message": "Tst", "requests": 4, "tokens": 400},
    ]
    ev_meet = [
        {"t": 0.0, "stage": "all", "type": "run_start", "message": "Meet", "requests": 0, "tokens": 0},
        {"t": 0.1, "stage": "tester", "type": "tester_pass", "message": "PASS!", "requests": 4, "tokens": 400},
    ]
    p_desks = tmp_path / "desks.html"
    p_desks.write_text(render_office_html(ev_desks, {"mode": "replay", "resume": True}), encoding="utf-8")
    p_meet = tmp_path / "meet.html"
    p_meet.write_text(render_office_html(ev_meet, {"mode": "replay", "resume": True}), encoding="utf-8")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 860})
            page.goto(p_desks.as_uri(), wait_until="load")
            page.wait_for_timeout(2800)
            page.screenshot(path=str(SHOTS_DIR / "after_all_desks.png"))

            # Kiem tra pixel mat ban PM (12*16+8, 5*16+6) phai la mau go ban PM (#9a5328), KHONG phai quan ao PM
            pm_desk_px = page.evaluate(
                "() => Array.from(document.getElementById('office-canvas').getContext('2d').getImageData(12*16+8, 5*16+6, 1, 1).data)"
            )
            assert pm_desk_px[0] > 120 and pm_desk_px[2] < 70, f"Pixel ban PM bi de boi nhan vat: {pm_desk_px}"

            page.goto(p_meet.as_uri(), wait_until="load")
            page.wait_for_timeout(1200)
            page.screenshot(path=str(SHOTS_DIR / "after_meeting_table.png"))
        finally:
            browser.close()


def test_live_1s_stages_no_teleport_and_walking_shots(tmp_path: Path) -> None:
    import math
    from pixel_office import LiveEventServer, render_office_html

    SHOTS_DIR.mkdir(parents=True, exist_ok=True)
    srv = LiveEventServer(run_id="fast-1s")
    srv.start()
    srv.reset("fast-1s", mode="live", project_name="fast-1s", theme="green")

    h = render_office_html([], {"mode": "ambient", "live_port": srv.port, "live_token": srv.token, "live_mode": True, "speed": 2.0})
    hp = tmp_path / "live_1s.html"
    hp.write_text(h, encoding="utf-8")

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 860})
                page.goto(hp.as_uri(), wait_until="load")
                page.wait_for_timeout(300)

                # Day chuoi su kien stage ~1 giay giong log Groq that
                fast_events = [
                    (0.0, {"t": 0.0, "stage": "all", "type": "run_start", "message": "Bắt đầu dự án fast-1s.", "requests": 0, "tokens": 0}),
                    (0.1, {"t": 0.1, "stage": "pm", "type": "stage_start", "message": "Đang chạy PM...", "requests": 0, "tokens": 0}),
                    (0.9, {"t": 0.9, "stage": "pm", "type": "stage_end", "message": "Hoàn thành PM (0.8s).", "requests": 1, "tokens": 900}),
                    (1.0, {"t": 1.0, "stage": "designer", "type": "stage_start", "message": "Đang chạy Designer...", "requests": 1, "tokens": 900}),
                    (1.8, {"t": 1.8, "stage": "designer", "type": "stage_end", "message": "Hoàn thành Designer (0.8s).", "requests": 2, "tokens": 1500, "theme": "green"}),
                    (1.9, {"t": 1.9, "stage": "dev", "type": "stage_start", "message": "Đang chạy Dev...", "requests": 2, "tokens": 1500}),
                    (2.8, {"t": 2.8, "stage": "dev", "type": "stage_end", "message": "Hoàn thành Dev (0.9s).", "requests": 3, "tokens": 4200}),
                    (2.9, {"t": 2.9, "stage": "tester", "type": "stage_start", "message": "Đang kiểm tra (Tester)...", "requests": 3, "tokens": 4200}),
                    (3.2, {"t": 3.2, "stage": "tester", "type": "tester_pass", "message": "Tester đạt PASS (0.3s).", "requests": 3, "tokens": 4200}),
                    (3.3, {"t": 3.3, "stage": "all", "type": "run_end", "message": "Hoàn tất (PASS) trong 3.3s.", "requests": 3, "tokens": 4200, "final_status": "PASS"}),
                ]
                pushed_idx = 0
                t0 = time.time()
                prev_pos: dict[str, tuple[float, float]] = {}
                prev_t = t0
                max_step_seen = 0.0
                walk_shots: set[str] = set()
                saw_immediate_req = False
                saw_post_run = False

                deadline = t0 + 38.0
                while time.time() < deadline:
                    elapsed = time.time() - t0
                    while pushed_idx < len(fast_events) and elapsed >= fast_events[pushed_idx][0]:
                        ev = dict(fast_events[pushed_idx][1])
                        ev["run_id"] = "fast-1s"
                        srv.push(ev)
                        if ev["type"] == "run_end":
                            srv.mark_done()
                        pushed_idx += 1

                    now = time.time()
                    dt_real = max(0.02, now - prev_t)
                    prev_t = now
                    ags = page.evaluate("() => window.__OFFICE_DEBUG.getAgents()")
                    for a in ags:
                        aid = a["id"]
                        px, py = float(a["px"]), float(a["py"])
                        if aid in prev_pos:
                            dist = math.hypot(px - prev_pos[aid][0], py - prev_pos[aid][1])
                            if dist > max_step_seen:
                                max_step_seen = dist
                            # Gioi han khung: speed 2.0 * 56 px/s * 1.8 catchup * dt * 1.5 <= ~300*dt + 8px
                            limit = max(14.0, 56.0 * 2.0 * 1.8 * dt_real * 1.6)
                            assert dist <= limit, f"Phat hien teleport cho {aid}: {dist:.1f}px > {limit:.1f}px"
                        prev_pos[aid] = (px, py)
                        if a["status"] == "walking" and aid not in walk_shots:
                            walk_shots.add(aid)
                            page.screenshot(path=str(SHOTS_DIR / f"walk_{aid}.png"))

                    stats_txt = page.locator("#hud-stats").inner_text()
                    st_txt = page.locator("#status-line").inner_text()
                    if "REQ: 3 | TOK: 4200" in stats_txt:
                        saw_immediate_req = True
                    if "Lượt gần nhất:" in st_txt:
                        saw_post_run = True
                        break
                    page.wait_for_timeout(60)

                print(f"1s-stages max_step={max_step_seen:.1f}px, walk_shots={sorted(walk_shots)}")
                assert saw_immediate_req, "REQ/TOK khong cap nhat ngay"
                assert saw_post_run, "Hang doi khong hoan tat run_end"
                assert len(walk_shots) >= 3, f"Thieu anh dang di bo: {walk_shots}"
            finally:
                browser.close()
    finally:
        srv.stop()


def test_backlog_speedup_no_teleport_and_no_bubble_overlap(tmp_path: Path) -> None:
    import math
    from pixel_office import LiveEventServer, render_office_html

    srv = LiveEventServer(run_id="backlog-1")
    srv.start()
    srv.reset("backlog-1", mode="live", project_name="backlog-1", theme="purple")
    # Day 10 su kien (> 25s ton dong) cung luc
    bulk = [
        {"t": 0.0, "stage": "all", "type": "run_start", "message": "Bắt đầu backlog.", "requests": 0, "tokens": 0},
        {"t": 0.1, "stage": "pm", "type": "stage_start", "message": "Đang chạy PM...", "requests": 0, "tokens": 0},
        {"t": 0.2, "stage": "pm", "type": "stage_end", "message": "Hoàn thành PM.", "requests": 1, "tokens": 500},
        {"t": 0.3, "stage": "designer", "type": "stage_start", "message": "Đang chạy Designer...", "requests": 1, "tokens": 500},
        {"t": 0.4, "stage": "designer", "type": "stage_end", "message": "Hoàn thành Designer.", "requests": 2, "tokens": 1000},
        {"t": 0.5, "stage": "dev", "type": "stage_start", "message": "Đang chạy Dev...", "requests": 2, "tokens": 1000},
        {"t": 0.6, "stage": "dev", "type": "stage_end", "message": "Hoàn thành Dev.", "requests": 3, "tokens": 2000},
        {"t": 0.7, "stage": "tester", "type": "stage_start", "message": "Đang kiểm tra (Tester)...", "requests": 3, "tokens": 2000},
        {"t": 0.8, "stage": "tester", "type": "tester_pass", "message": "Tester đạt PASS.", "requests": 3, "tokens": 2000},
        {"t": 0.9, "stage": "all", "type": "run_end", "message": "Hoàn tất (PASS).", "requests": 3, "tokens": 2000, "final_status": "PASS"},
    ]
    for ev in bulk:
        srv.push(ev)
    srv.mark_done()

    h = render_office_html([], {"mode": "ambient", "live_port": srv.port, "live_token": srv.token, "live_mode": True, "speed": 2.0})
    hp = tmp_path / "backlog.html"
    hp.write_text(h, encoding="utf-8")

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 860})
                page.goto(hp.as_uri(), wait_until="load")
                page.wait_for_timeout(450)
                lag_visible = page.locator("#hud-lag").is_visible()
                assert lag_visible, "Khong hien thi chi bao dang chieu lai khi ton dong > 25s"

                prev_pos: dict[str, tuple[float, float]] = {}
                prev_t = time.time()
                finished = False
                deadline = time.time() + 30.0
                while time.time() < deadline:
                    now = time.time()
                    dt_real = max(0.02, now - prev_t)
                    prev_t = now
                    ags = page.evaluate("() => window.__OFFICE_DEBUG.getAgents()")
                    for a in ags:
                        aid = a["id"]
                        px, py = float(a["px"]), float(a["py"])
                        if aid in prev_pos:
                            dist = math.hypot(px - prev_pos[aid][0], py - prev_pos[aid][1])
                            limit = max(14.0, 56.0 * 2.0 * 1.8 * dt_real * 1.6)
                            assert dist <= limit, f"Teleport khi tang toc backlog cho {aid}: {dist:.1f}px"
                        prev_pos[aid] = (px, py)

                    # Kiem tra cac bong bong hien thi khong chong len nhau
                    boxes = page.evaluate(
                        "() => Array.from(document.querySelectorAll('.bubble')).filter(b => b.style.display !== 'none').map(b => { const r = b.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; })"
                    )
                    for i in range(len(boxes)):
                        for j in range(i + 1, len(boxes)):
                            ax1, ay1, ax2, ay2 = boxes[i]
                            bx1, by1, bx2, by2 = boxes[j]
                            assert not (ax1 < bx2 and ax2 > bx1 and ay1 < by2 and ay2 > by1), f"Bong bong chong nhau: {boxes[i]} vs {boxes[j]}"

                    if "Lượt gần nhất:" in page.locator("#status-line").inner_text():
                        finished = True
                        break
                    page.wait_for_timeout(60)
                assert finished, "Backlog khong hoan tat dung thu tu"
            finally:
                browser.close()
    finally:
        srv.stop()


def test_vietnamese_diacritics_in_workflow_logs_and_events(tmp_path: Path, monkeypatch) -> None:
    from types import SimpleNamespace
    import config
    import workflow

    fake_out = tmp_path / "output"
    monkeypatch.setattr(config, "OUTPUT_DIR", fake_out)
    monkeypatch.setattr(workflow, "OUTPUT_DIR", fake_out)
    monkeypatch.setenv("TESTER_USE_BROWSER", "false")
    monkeypatch.setattr(workflow, "create_dev_agent", lambda pd, model_name=None: SimpleNamespace(llm=SimpleNamespace(model="mock-dev")))
    monkeypatch.setattr(
        workflow,
        "_call_direct_llm",
        lambda ag, pr, lbl, ol, budget_state=None: (
            "=== FILE: index.html ===\n<!doctype html><html><body><div id=\"app\">OK</div></body></html>\n=== END FILE ===\n"
            "=== FILE: style.css ===\nbody{margin:0}\n=== END FILE ===\n"
        ),
    )

    proj = fake_out / "vn-log"
    proj.mkdir(parents=True)
    (proj / "spec.md").write_text("# Spec\n## Mục tiêu\nA\n## Tính năng\n- B\n## Yêu cầu giao diện\n- C\n", encoding="utf-8")

    logs: list[str] = []
    events: list[dict] = []
    workflow.run_studio(
        request="test",
        project_name="vn-log",
        stages=["dev"],
        reuse_existing=True,
        on_log=lambda a, m: logs.append(m),
        on_event=events.append,
    )
    joined_logs = "\n".join(logs)
    for bad in ("Bat dau", "Hoan thanh", "Dang goi", "Hoan tat"):
        assert bad not in joined_logs, f"Con log khong dau '{bad}': {joined_logs}"
    assert "Bắt đầu" in joined_logs and "Hoàn thành" in joined_logs and "Hoàn tất" in joined_logs
