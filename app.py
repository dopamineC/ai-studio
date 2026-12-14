"""Giao dien Streamlit cho AI Software Studio (Giai doan 2: PM -> Designer -> Dev -> Tester <-> Fix Loop)."""

from __future__ import annotations

import io
import json
import queue
import threading
import time
import zipfile
from datetime import datetime
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components
from bs4 import BeautifulSoup

from config import (
    LLM_FALLBACK_MODEL,
    OUTPUT_DIR,
    get_agent_mode,
    get_api_key_for_model,
    get_model_for_agent,
    mask_secrets,
)
from tools.file_tool import resolve_safe_path, safe_list_files, safe_read_file
from pixel_office import (
    LiveEventServer,
    get_singleton_live_server,
    load_demo_timeline,
    render_office_html,
    validate_timeline,
)
from workflow import StudioResult, run_studio

st.set_page_config(
    page_title="AI Software Studio",
    page_icon="🤖",
    layout="wide",
)


def _list_existing_projects() -> list[str]:
    if not OUTPUT_DIR.exists():
        return []
    return sorted(
        (p.name for p in OUTPUT_DIR.iterdir() if p.is_dir() and not p.name.startswith(".")),
        reverse=True,
    )


def _list_project_file_paths(project_dir: Path) -> list[str]:
    listing = safe_list_files(project_dir)
    if listing.startswith("("):
        return []
    files: list[str] = []
    for line in listing.splitlines():
        if line.startswith("- "):
            name_part = line[2:].rsplit(" (", 1)[0].strip()
            if name_part:
                files.append(name_part)
    return files


def build_inlined_html_preview(project_dir: Path) -> tuple[str | None, str | None]:
    """Doc index.html va inline CSS/JS cuc bo trong bo nho de xem truoc qua components.html."""
    try:
        html_raw = safe_read_file(project_dir, "index.html", max_chars=200000)
    except FileNotFoundError:
        return None, "Chưa tìm thấy file `index.html` trong thư mục dự án."
    except Exception as exc:
        return None, f"Không thể đọc `index.html`: {mask_secrets(str(exc))}"

    soup = BeautifulSoup(html_raw, "html.parser")
    warnings: list[str] = []

    for link in soup.find_all("link"):
        rel = [r.lower() for r in (link.get("rel") or [])]
        href = link.get("href")
        if "stylesheet" in rel and isinstance(href, str) and not href.startswith(("http://", "https://", "data:")):
            clean_href = href.split("?", 1)[0].split("#", 1)[0]
            try:
                css_text = safe_read_file(project_dir, clean_href, max_chars=200000)
                style_tag = soup.new_tag("style")
                style_tag.string = css_text
                link.replace_with(style_tag)
            except Exception:
                warnings.append(f"Thiếu file CSS `{clean_href}`")

    for script in soup.find_all("script"):
        src = script.get("src")
        if isinstance(src, str) and not src.startswith(("http://", "https://", "data:")):
            clean_src = src.split("?", 1)[0].split("#", 1)[0]
            try:
                js_text = safe_read_file(project_dir, clean_src, max_chars=200000)
                new_script = soup.new_tag("script")
                new_script.string = js_text
                script.replace_with(new_script)
            except Exception:
                warnings.append(f"Thiếu file JS `{clean_src}`")

    warn_msg = "; ".join(warnings) if warnings else None
    return str(soup), warn_msg


def _build_project_zip(project_dir: Path, file_names: list[str]) -> bytes:
    """Nen toan bo file du an thanh .zip trong bo nho qua resolve_safe_path."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fname in file_names:
            target = resolve_safe_path(project_dir, fname)
            zf.writestr(fname, target.read_bytes())
    buf.seek(0)
    return buf.getvalue()


def _init_session_state() -> None:
    defaults = {
        "is_running": False,
        "logs": [],
        "stage_statuses": {"PM": "Chờ", "Designer": "Chờ", "Dev": "Chờ", "Tester": "Chờ"},
        "last_result": None,
        "selected_project": "",
        "log_queue": None,
        "live_server": None,
        "live_events": [],
        "live_run_id": "",
        "live_project_name": "",
        "live_theme": "blue",
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v
    _get_singleton_live_server()


@st.cache_resource
def _get_singleton_live_server() -> LiveEventServer:
    return get_singleton_live_server()


def _stop_live_server() -> None:
    srv = st.session_state.get("live_server")
    if srv is not None:
        try:
            srv.mark_done()
        except Exception:
            pass
        st.session_state.live_server = None


def _start_live_server(run_id: str, project_name: str) -> LiveEventServer:
    srv = _get_singleton_live_server()
    if srv.port == 0:
        srv.start()
    srv.reset(run_id)
    st.session_state.live_server = srv
    st.session_state.live_run_id = run_id
    st.session_state.live_project_name = project_name
    st.session_state.live_events = []
    st.session_state.live_theme = "blue"
    return srv


def _start_background_run(
    request: str,
    project_name: str | None,
    stages: list[str],
    reuse_existing: bool,
) -> None:
    """Khoi chay run_studio trong thread nen, tuyet doi khong goi st.* trong thread."""
    q: queue.Queue = queue.Queue()
    st.session_state.log_queue = q
    st.session_state.is_running = True
    st.session_state.logs = []
    st.session_state.last_result = None
    st.session_state.stage_statuses = {
        "PM": "Chờ" if "pm" in stages else "Bỏ qua",
        "Designer": "Chờ" if "designer" in stages else "Bỏ qua",
        "Dev": "Chờ" if "dev" in stages else "Bỏ qua",
        "Tester": "Chờ" if "tester" in stages else "Bỏ qua",
    }
    run_id = datetime.now().strftime("%H%M%S%f")[:10]
    srv = _start_live_server(run_id, (project_name or "").strip() or "ai-studio")

    def on_log(agent: str, message: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        safe_msg = mask_secrets(message)
        q.put(("log", f"[{ts}] [{agent}] {safe_msg}"))
        if agent in ("PM", "Designer", "Dev", "Tester"):
            if "sua loi (vong" in safe_msg and "Bat dau" in safe_msg:
                q.put(("stage", "Dev", "Sửa lỗi..."))
            elif "Bat dau" in safe_msg:
                q.put(("stage", agent, "Đang chạy..."))
            elif "Hoan thanh" in safe_msg:
                if agent == "Tester" and ": FAIL" in safe_msg:
                    q.put(("stage", agent, "FAIL"))
                elif agent == "Tester" and ": PASS" in safe_msg:
                    q.put(("stage", agent, "PASS"))
                else:
                    q.put(("stage", agent, "Xong"))
            elif "[THAT BAI]" in safe_msg or "[LOI]" in safe_msg or "[TIMEOUT]" in safe_msg:
                q.put(("stage", agent, "Lỗi"))

    def on_event(ev: dict) -> None:
        srv.push(ev)
        q.put(("event", ev))

    def worker() -> None:
        try:
            result = run_studio(
                request=request,
                project_name=project_name,
                on_log=on_log,
                stages=stages,
                reuse_existing=reuse_existing,
                on_event=on_event,
            )
            q.put(("done", result))
        finally:
            srv.mark_done()

    threading.Thread(target=worker, daemon=True).start()


def _start_demo_live_run() -> None:
    """Phat replay_demo.json qua dung duong ong live (khong goi LLM, khong ton quota)."""
    q: queue.Queue = queue.Queue()
    st.session_state.log_queue = q
    st.session_state.is_running = True
    st.session_state.logs = []
    st.session_state.last_result = None
    st.session_state.stage_statuses = {"PM": "Chờ", "Designer": "Chờ", "Dev": "Chờ", "Tester": "Chờ"}
    run_id = "demo-" + datetime.now().strftime("%H%M%S")
    srv = _start_live_server(run_id, "demo-studio")

    def worker() -> None:
        demo_events = load_demo_timeline()
        stage_map = {"pm": "PM", "designer": "Designer", "dev": "Dev", "tester": "Tester"}
        try:
            start_ev = {
                "t": 0.0,
                "stage": "all",
                "type": "run_start",
                "message": "Bắt đầu chạy thử (không tốn request).",
                "requests": 0,
                "tokens": 0,
                "run_id": run_id,
                "fix_round": 0,
            }
            srv.push(start_ev)
            q.put(("event", start_ev))
            q.put(("log", "[DEMO] Bắt đầu chạy thử Văn phòng Pixel (không tốn request)."))

            prev_t = 0.0
            for raw in demo_events:
                gap = max(0.3, min(1.4, (float(raw["t"]) - prev_t) * 0.45))
                prev_t = float(raw["t"])
                time.sleep(gap)
                ev = dict(raw)
                ev["run_id"] = run_id
                ev["fix_round"] = 1 if ev["stage"] == "dev" and ev["t"] > 18 else 0
                if ev["stage"] == "designer" and ev["type"] == "stage_end":
                    ev["theme"] = "blue"
                if ev["type"] == "run_end":
                    ev["final_status"] = "PASS"
                srv.push(ev)
                q.put(("event", ev))
                lbl = stage_map.get(ev["stage"], "Studio")
                q.put(("log", f"[DEMO] [{lbl}] {ev['message']}"))
                if lbl in stage_map.values():
                    if ev["type"] == "stage_start":
                        q.put(("stage", lbl, "Đang chạy..."))
                    elif ev["type"] == "stage_end":
                        q.put(("stage", lbl, "Xong"))
                    elif ev["type"] == "tester_fail":
                        q.put(("stage", "Tester", "FAIL"))
                    elif ev["type"] == "tester_pass":
                        q.put(("stage", "Tester", "PASS"))
        finally:
            if not any(e.get("type") == "run_end" for e in srv.snapshot()):
                end_ev = {
                    "t": 15.0,
                    "stage": "all",
                    "type": "run_end",
                    "message": "Hoàn tất chạy thử.",
                    "requests": 4,
                    "tokens": 9620,
                    "run_id": run_id,
                    "fix_round": 1,
                    "final_status": "PASS",
                }
                srv.push(end_ev)
                q.put(("event", end_ev))
            srv.mark_done()
            q.put(("done", None))

    threading.Thread(target=worker, daemon=True).start()


def _render_sidebar() -> None:
    with st.sidebar:
        st.header("Cấu hình văn phòng AI")
        agents_info = [
            ("PM", "pm"),
            ("Designer", "designer"),
            ("Dev", "dev"),
            ("Tester", "tester"),
        ]
        missing_providers: set[str] = set()
        for label, key in agents_info:
            model = get_model_for_agent(key)
            mode = get_agent_mode(key)
            st.markdown(f"- **{label}**: `{model}` (`{mode}`)")
            api_key = get_api_key_for_model(model)
            if not api_key or api_key.startswith("your_"):
                provider = model.split("/", 1)[0].upper() if "/" in model else "LLM"
                missing_providers.add(provider)

        if LLM_FALLBACK_MODEL:
            st.caption(f"Dự phòng khi hết quota ngày: `{LLM_FALLBACK_MODEL}`")

        if missing_providers:
            st.warning(
                f"Thiếu API key trong `.env` cho provider: {', '.join(sorted(missing_providers))}. "
                "Vui lòng bổ sung trước khi chạy."
            )

        st.divider()
        st.subheader("Dự án trong `output/`")
        existing = _list_existing_projects()
        options = ["(Chưa chọn)"] + existing
        current = st.session_state.selected_project
        idx = options.index(current) if current in options else 0
        chosen = st.selectbox(
            "Chọn dự án cũ để xem lại",
            options=options,
            index=idx,
            disabled=st.session_state.is_running,
        )
        if chosen != "(Chưa chọn)":
            st.session_state.selected_project = chosen
        elif st.session_state.selected_project not in existing:
            st.session_state.selected_project = ""


def _render_project_viewer(project_name: str, result: StudioResult | None) -> None:
    project_dir = (OUTPUT_DIR / project_name).resolve()
    if not project_dir.exists():
        st.warning(f"Không tìm thấy thư mục dự án `{project_name}`.")
        return

    st.subheader(f"Sản phẩm dự án: `{project_name}`")

    if result is not None and result.project_name == project_name:
        if result.success:
            st.success(f"Kết luận: **{result.final_status}** | Thời gian: {result.total_time}s | Số vòng sửa: {result.fix_rounds}")
        else:
            st.error(f"Trạng thái: **{result.final_status}** — {result.error or 'Quá trình chạy gặp lỗi.'}")

        c1, c2, c3, c4, c5 = st.columns(5)
        c1.metric("Tổng thời gian", f"{result.total_time}s")
        c2.metric("Tổng LLM requests", str(result.llm_request_count))
        c3.metric("Tổng token", f"{result.total_tokens:,}")
        c4.metric("Vòng sửa lỗi", str(result.fix_rounds))
        c5.metric("Số file", str(len(result.files)))

        if result.tester_verdicts:
            st.caption(f"Kết luận Tester từng vòng: {' → '.join(result.tester_verdicts)}")
        if result.stage_requests or result.model_requests:
            st.caption(f"Chi tiết request — Theo stage: {result.stage_requests} | Theo model: {result.model_requests}")
        if result.stage_tokens or result.model_tokens:
            st.caption(f"Chi tiết token — Theo stage: {result.stage_tokens} | Theo model: {result.model_tokens}")
        if result.html_check:
            st.info(f"Kiểm tra HTML: {result.html_check}")

    file_names = _list_project_file_paths(project_dir)
    if not file_names:
        st.info("Thư mục dự án chưa có file nào.")
        return

    col_zip, col_stage, col_btn = st.columns([1.2, 1.2, 1])
    with col_zip:
        zip_bytes = _build_project_zip(project_dir, file_names)
        st.download_button(
            label="Tải toàn bộ dự án (.zip)",
            data=zip_bytes,
            file_name=f"{project_name}.zip",
            mime="application/zip",
        )
    with col_stage:
        rerun_stage = st.selectbox(
            "Chạy lại từ stage...",
            options=["designer", "dev", "tester"],
            index=1,
            disabled=st.session_state.is_running,
            label_visibility="collapsed",
        )
    with col_btn:
        has_spec = "spec.md" in file_names
        if st.button(
            f"Chạy lại stage {rerun_stage.capitalize()}",
            disabled=(st.session_state.is_running or not has_spec),
            help="Dùng lại các file sẵn có (spec.md...) để tiết kiệm quota",
        ):
            _start_background_run(
                request="",
                project_name=project_name,
                stages=[rerun_stage],
                reuse_existing=True,
            )
            st.rerun()

    tab_preview, tab_report, tab_shot, tab_files = st.tabs([
        "Xem trước trang web",
        "Báo cáo Tester (test_report.md)",
        "Ảnh chụp màn hình",
        f"Danh sách & Nội dung file ({len(file_names)})",
    ])

    with tab_preview:
        html_preview, warn_msg = build_inlined_html_preview(project_dir)
        if warn_msg:
            st.warning(warn_msg)
        if html_preview:
            components.html(html_preview, height=480, scrolling=True)

    with tab_report:
        if "test_report.md" in file_names:
            st.markdown(safe_read_file(project_dir, "test_report.md"))
        else:
            st.info("Dự án này chưa có `test_report.md`.")

    with tab_shot:
        theme_info = result.designer_theme if (result and result.project_name == project_name) else None
        if not theme_info and "designer_meta.json" in file_names:
            try:
                theme_info = json.loads(safe_read_file(project_dir, "designer_meta.json"))
            except Exception:
                theme_info = None
        if theme_info:
            t_name = theme_info.get("theme", "blue")
            t_acc = theme_info.get("accent") or "mặc định"
            t_reason = theme_info.get("reason") or theme_info.get("lý_do") or ""
            st.info(f"**Chủ đề Designer chọn:** `{t_name}` (accent: `{t_acc}`)" + (f" — {t_reason}" if t_reason else ""))

        has_desk = "screenshot.png" in file_names
        has_mob = "screenshot-mobile.png" in file_names
        if has_desk or has_mob:
            col_d, col_m = st.columns([2, 1])
            with col_d:
                if has_desk:
                    shot_path = resolve_safe_path(project_dir, "screenshot.png")
                    st.image(str(shot_path), caption="Desktop (1280px)", use_container_width=True)
                else:
                    st.info("Chưa có `screenshot.png` (1280px).")
            with col_m:
                if has_mob:
                    mob_path = resolve_safe_path(project_dir, "screenshot-mobile.png")
                    st.image(str(mob_path), caption="Mobile (375px)", use_container_width=True)
                else:
                    st.info("Chưa có `screenshot-mobile.png` (375px).")
        else:
            st.info("Chưa có ảnh chụp màn hình (Playwright chưa bật hoặc chưa cài Chromium).")

    with tab_files:
        for fname in file_names:
            if fname.endswith(".png"):
                shot_path = resolve_safe_path(project_dir, fname)
                st.download_button(
                    label=f"Tải {fname}",
                    data=shot_path.read_bytes(),
                    file_name=Path(fname).name,
                    mime="image/png",
                    key=f"dl_{project_name}_{fname}",
                )
                continue

            with st.expander(fname, expanded=(fname == "spec.md")):
                try:
                    content = safe_read_file(project_dir, fname)
                except Exception as exc:
                    st.error(f"Lỗi đọc file `{fname}`: {mask_secrets(str(exc))}")
                    continue

                ext = Path(fname).suffix.lstrip(".")
                lang = {"html": "html", "css": "css", "js": "javascript", "md": "markdown"}.get(ext, "text")
                st.code(content, language=lang)
                st.download_button(
                    label=f"Tải {fname}",
                    data=content.encode("utf-8"),
                    file_name=Path(fname).name,
                    mime="text/plain",
                    key=f"dl_{project_name}_{fname}",
                )


def main() -> None:
    _init_session_state()
    _render_sidebar()

    st.title("AI Software Studio")
    st.caption("Biến yêu cầu tiếng Việt thành website chạy được thật (PM → Designer → Dev → Tester ↔ Sửa lỗi)")

    tab_studio, tab_office = st.tabs(["Xây dựng sản phẩm", "Văn phòng"])

    with tab_office:
        col_demo, col_note = st.columns([1, 3])
        with col_demo:
            if st.button(
                "Chạy thử (không tốn request)",
                disabled=st.session_state.is_running,
                use_container_width=True,
            ):
                _start_demo_live_run()
                st.rerun()
        with col_note:
            st.caption("Văn phòng Pixel 2D: tự động đồng bộ khi chạy thật, hỗ trợ chạy thử không tốn quota và xem lại `events.json`.")

        office_placeholder = st.empty()

        def _render_office_panel() -> None:
            srv: LiveEventServer | None = st.session_state.get("live_server")
            if st.session_state.is_running and srv is not None:
                cur_events = srv.snapshot() or st.session_state.live_events or [
                    {
                        "t": 0.0,
                        "stage": "all",
                        "type": "run_start",
                        "message": "Đang kết nối văn phòng live...",
                        "requests": 0,
                        "tokens": 0,
                    }
                ]
                html = render_office_html(
                    cur_events,
                    options={
                        "project_name": st.session_state.live_project_name or "ai-studio",
                        "theme": st.session_state.live_theme or "blue",
                        "autoplay": True,
                        "speed": 1.0,
                        "live_port": srv.port,
                        "live_token": srv.token,
                        "live_run_id": st.session_state.live_run_id,
                        "live_mode": True,
                        "resume": len(cur_events) > 1,
                    },
                )
                with office_placeholder.container():
                    components.html(html, height=790, scrolling=False)
                return

            sel = st.session_state.selected_project
            proj_label = sel or (st.session_state.live_project_name or "demo-studio")
            theme_choice = st.session_state.live_theme or "blue"
            last_res: StudioResult | None = st.session_state.last_result
            if last_res and isinstance(last_res.designer_theme, dict):
                theme_choice = str(last_res.designer_theme.get("theme") or theme_choice)
            elif sel:
                meta_p = OUTPUT_DIR / sel / "designer_meta.json"
                if meta_p.exists():
                    try:
                        theme_choice = str(json.loads(meta_p.read_text(encoding="utf-8")).get("theme") or theme_choice)
                    except Exception:
                        pass

            events_to_show = None
            info_notice = ""
            if sel:
                ev_path = OUTPUT_DIR / sel / "events.json"
                if ev_path.exists():
                    try:
                        events_to_show = validate_timeline(json.loads(ev_path.read_text(encoding="utf-8")))
                    except Exception:
                        events_to_show = None
                if events_to_show is None:
                    info_notice = f"Dự án `{sel}` chưa có lịch sử sự kiện (`events.json`), đang hiển thị kịch bản mẫu."
                    events_to_show = load_demo_timeline()
            elif st.session_state.live_events:
                events_to_show = st.session_state.live_events
            else:
                events_to_show = load_demo_timeline()

            with office_placeholder.container():
                if info_notice:
                    st.info(info_notice)
                office_html = render_office_html(
                    events_to_show,
                    options={"project_name": proj_label, "theme": theme_choice, "autoplay": True, "speed": 1.0},
                )
                components.html(office_html, height=790, scrolling=False)

        _render_office_panel()

    with tab_studio:
        with st.form("studio_form"):
            request_text = st.text_area(
                "Mô tả website bạn muốn tạo",
                placeholder="Ví dụ: Làm trang giới thiệu LLM có một ảnh minh họa và một liên kết",
                height=100,
            )
            project_name_input = st.text_input(
                "Tên dự án (tùy chọn, để trống sẽ tự sinh)",
                placeholder="vi-du-gioi-thieu-llm",
            )
            submitted = st.form_submit_button(
                "Chạy văn phòng AI",
                disabled=st.session_state.is_running,
                type="primary",
            )

        if submitted:
            if not request_text.strip():
                st.warning("Vui lòng nhập mô tả yêu cầu trước khi chạy.")
            else:
                _start_background_run(
                    request=request_text.strip(),
                    project_name=project_name_input.strip() or None,
                    stages=["pm", "designer", "dev", "tester"],
                    reuse_existing=False,
                )
                st.rerun()

        status_placeholder = st.empty()
        log_placeholder = st.empty()

        def _draw_live_status() -> None:
            with status_placeholder.container():
                cols = st.columns(4)
                res: StudioResult | None = st.session_state.last_result
                for idx, stage_name in enumerate(("PM", "Designer", "Dev", "Tester")):
                    st_val = st.session_state.stage_statuses.get(stage_name, "Chờ")
                    if res is not None and stage_name in res.stage_timings and st_val in ("Xong", "PASS", "FAIL"):
                        st_val = f"{st_val} ({res.stage_timings[stage_name]}s)"
                    cols[idx].metric(f"Stage {stage_name}", st_val)

            with log_placeholder.container():
                if st.session_state.logs:
                    st.subheader("Nhật ký hoạt động (Realtime)")
                    st.code("\n".join(st.session_state.logs), language="text")

        if st.session_state.is_running and st.session_state.log_queue is not None:
            q: queue.Queue = st.session_state.log_queue
            finished = False
            while not finished:
                updated = False
                while not q.empty():
                    item = q.get_nowait()
                    kind = item[0]
                    if kind == "log":
                        st.session_state.logs.append(item[1])
                        updated = True
                    elif kind == "stage":
                        st.session_state.stage_statuses[item[1]] = item[2]
                        updated = True
                    elif kind == "event":
                        ev_item = item[1]
                        st.session_state.live_events.append(ev_item)
                        if isinstance(ev_item, dict) and ev_item.get("theme"):
                            st.session_state.live_theme = str(ev_item["theme"])
                        updated = True
                    elif kind == "done":
                        result: StudioResult | None = item[1]
                        if result is not None:
                            st.session_state.last_result = result
                            if result.project_name:
                                st.session_state.selected_project = result.project_name
                            if isinstance(result.designer_theme, dict) and result.designer_theme.get("theme"):
                                st.session_state.live_theme = str(result.designer_theme["theme"])
                        st.session_state.is_running = False
                        finished = True
                        updated = True
                if updated:
                    _draw_live_status()
                if not finished:
                    time.sleep(0.15)
            time.sleep(0.6)
            _stop_live_server()
            st.rerun()
        else:
            _draw_live_status()

        if not st.session_state.is_running and st.session_state.selected_project:
            st.divider()
            _render_project_viewer(st.session_state.selected_project, st.session_state.last_result)


if __name__ == "__main__":
    main()
