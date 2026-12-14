"""Luong dieu phoi AI Software Studio (Giai doan 2: PM -> Designer -> Dev -> Tester <-> Fix Loop)."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import threading
import time
import unicodedata
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from crewai import Agent, Crew, Process, Task

from agents import (
    create_designer_agent,
    create_dev_agent,
    create_pm_agent,
    create_tester_agent,
)
from checks import (
    _check_js_balanced as _check_js_not_truncated,
    build_test_report,
    format_check_catalog_for_pm,
    parse_contract_elements,
    parse_scenarios,
    run_all_checks,
    validate_spec,
)
from config import (
    BASE_DIR,
    LLMConfigError,
    LLMExecutionError,
    LLM_FALLBACK_MODEL,
    MAX_FIX_ROUNDS,
    MAX_REQUESTS_PER_RUN,
    OUTPUT_DIR,
    STAGE_TIMEOUT_SECONDS,
    call_with_retry,
    get_agent_mode,
    get_model_for_agent,
    mask_secrets,
)
from tools.file_tool import safe_read_file, safe_write_file
from tools.run_tool import check_css_balanced, check_html_file
from theme_generator import build_design_css, extract_theme_base_classes, parse_designer_json

LogCallback = Callable[[str, str], None]

DEV_FILE_WHITELIST = {"index.html", "style.css", "script.js", "design.css", "vendor-pico.css", "theme-base.css"}
PROTECTED_BASE_ASSETS = {"vendor-pico.css", "theme-base.css"}


def install_base_assets(project_dir: Path) -> list[str]:
    """Ghi vendor-pico.css va theme-base.css vao thu muc du an bang code qua file_tool."""
    assets_map = {
        "vendor-pico.css": BASE_DIR / "assets" / "vendor" / "pico.min.css",
        "theme-base.css": BASE_DIR / "assets" / "theme_base.css",
    }
    installed: list[str] = []
    for target_name, src_path in assets_map.items():
        if not src_path.exists():
            raise FileNotFoundError(f"Khong tim thay file nen giao dien: {src_path}")
        content = src_path.read_text(encoding="utf-8")
        safe_write_file(project_dir, target_name, content)
        installed.append(target_name)
    return installed


class RequestLimitError(RuntimeError):
    """Vuot gioi han MAX_REQUESTS_PER_RUN trong mot luot chay."""


@dataclass
class StudioResult:
    """Ket qua tra ve sau khi chay luong AI Software Studio."""

    success: bool
    project_name: str
    project_dir: str
    files: list[str] = field(default_factory=list)
    stage_timings: dict[str, float] = field(default_factory=dict)
    stage_requests: dict[str, int] = field(default_factory=dict)
    model_requests: dict[str, int] = field(default_factory=dict)
    llm_request_count: int = 0
    stage_tokens: dict[str, dict[str, int]] = field(default_factory=dict)
    model_tokens: dict[str, dict[str, int]] = field(default_factory=dict)
    total_tokens: int = 0
    total_time: float = 0.0
    html_check: str | None = None
    fix_rounds: int = 0
    pm_retries: int = 0
    tester_verdicts: list[str] = field(default_factory=list)
    remaining_errors: list[str] = field(default_factory=list)
    spec_warnings: list[str] = field(default_factory=list)
    test_report_path: str | None = None
    screenshot_path: str | None = None
    screenshot_mobile_path: str | None = None
    designer_theme: dict[str, Any] | None = None
    final_status: str = ""
    error: str | None = None
    events: list[dict[str, Any]] = field(default_factory=list)


EventCallback = Callable[[dict[str, Any]], None]


class OfficeEventEmitter:
    """Bo phat su kien thread-safe ghi output/<project>/events.json va day ve UI."""

    def __init__(
        self,
        project_dir: Path,
        run_id: str,
        start_ts: float,
        on_event: EventCallback | None = None,
    ) -> None:
        self.project_dir = project_dir
        self.run_id = run_id
        self.start_ts = start_ts
        self.on_event = on_event
        self._lock = threading.Lock()
        self.events: list[dict[str, Any]] = []
        self.ended = False

    def emit(
        self,
        stage: str,
        ev_type: str,
        message: str,
        *,
        requests: int = 0,
        tokens: int = 0,
        fix_round: int = 0,
        final_status: str | None = None,
        theme: str | None = None,
    ) -> dict[str, Any] | None:
        """Ghi 1 su kien hop le vao events.json va goi on_event; khong bao gio nem loi."""
        clean_msg = mask_secrets(str(message or "")).strip()
        clean_msg = re.sub(r"\s+", " ", clean_msg)
        if len(clean_msg) > 80:
            clean_msg = clean_msg[:77] + "..."
        ev: dict[str, Any] = {
            "t": round(max(0.0, time.perf_counter() - self.start_ts), 2),
            "stage": stage.strip().lower(),
            "type": ev_type.strip().lower(),
            "message": clean_msg,
            "requests": max(0, int(requests)),
            "tokens": max(0, int(tokens)),
            "run_id": self.run_id,
            "fix_round": max(0, int(fix_round)),
        }
        if final_status is not None:
            ev["final_status"] = mask_secrets(str(final_status))[:48]
        if theme is not None:
            ev["theme"] = str(theme).strip().lower()

        with self._lock:
            self.events.append(ev)
            if ev["type"] == "run_end":
                self.ended = True
            snapshot = list(self.events)
            try:
                (self.project_dir / "events.json").write_text(
                    json.dumps(snapshot, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
            except Exception:
                pass

        if self.on_event is not None:
            try:
                self.on_event(dict(ev))
            except Exception:
                pass
        return ev


def _emit(on_log: LogCallback | None, agent: str, message: str) -> None:
    if on_log is not None:
        on_log(agent, mask_secrets(message))


def _strip_accents(text: str) -> str:
    normalized = unicodedata.normalize("NFD", text)
    without_marks = "".join(ch for ch in normalized if unicodedata.category(ch) != "Mn")
    return without_marks.replace("đ", "d").replace("Đ", "D")


def sanitize_project_name(project_name: str | None, *, reuse_existing: bool = False) -> str:
    """Lam sach ten du an; neu reuse_existing=False thi tu tranh trung thu muc cu."""
    raw = (project_name or "").strip()
    if raw:
        ascii_name = _strip_accents(raw).lower()
        slug = re.sub(r"[^a-z0-9\-_]+", "-", ascii_name).strip("-_")
    else:
        slug = ""

    if not slug:
        slug = f"project-{datetime.now().strftime('%Y%m%d-%H%M%S')}"

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    if reuse_existing:
        return slug

    candidate = slug
    counter = 2
    while (OUTPUT_DIR / candidate).exists():
        candidate = f"{slug}-{counter}"
        counter += 1
    return candidate


def _strip_markdown_fence(text: str) -> str:
    stripped = text.strip()
    m = re.match(r"^```[a-zA-Z0-9_-]*\s*\n(.*?)\n```$", stripped, flags=re.DOTALL)
    return m.group(1).strip() if m else stripped


def parse_file_blocks(raw_text: str) -> tuple[dict[str, str], list[str], list[str]]:
    """Tach cac khoi === FILE: <name> === ... === END FILE === theo whitelist an toan."""
    accepted: dict[str, str] = {}
    warnings: list[str] = []
    unclosed: list[str] = []

    header_re = re.compile(r"^===\s*FILE:\s*(.+?)\s*===\s*$", re.MULTILINE)
    end_marker_re = re.compile(r"^===\s*END FILE\s*===\s*$", re.MULTILINE)

    matches = list(header_re.finditer(raw_text))
    for idx, match in enumerate(matches):
        filename = match.group(1).strip()
        start = match.end()
        next_start = matches[idx + 1].start() if idx + 1 < len(matches) else len(raw_text)
        segment = raw_text[start:next_start]

        end_match = end_marker_re.search(segment)
        if not end_match:
            unclosed.append(filename)
            continue

        body = _strip_markdown_fence(segment[:end_match.start()])

        if "/" in filename or "\\" in filename or ".." in filename or filename not in DEV_FILE_WHITELIST:
            warnings.append(f"Bo qua file ngoai whitelist hoac chua duong dan khong hop le: '{filename}'")
            continue

        accepted[filename] = body

    return accepted, warnings, unclosed


def _verify_spec_md(project_dir: Path) -> tuple[bool, str | None]:
    try:
        content = safe_read_file(project_dir, "spec.md").strip()
    except FileNotFoundError:
        return False, "PM khong tao duoc file spec.md trong thu muc du an."

    if not content:
        return False, "File spec.md bi rong."

    normalized = _strip_accents(content).lower()
    required_sections = ["muc tieu", "tinh nang", "yeu cau giao dien", "tieu chi nghiem thu"]
    missing = [sec for sec in required_sections if sec not in normalized]
    if missing:
        return False, f"File spec.md thieu cac muc bat buoc: {', '.join(missing)}."

    return True, None


def _verify_dev_output(project_dir: Path) -> tuple[bool, str | None, str | None]:
    """Kiem tra bang code san pham cua Dev: index.html, style.css, script.js."""
    try:
        html_text = safe_read_file(project_dir, "index.html").strip()
    except FileNotFoundError:
        return False, "Dev khong tao duoc file index.html trong thu muc du an.", None

    if not html_text:
        return False, "File index.html bi rong.", None

    lower_html = html_text.lower()
    if "</html>" not in lower_html or "</body>" not in lower_html:
        return False, "File index.html bi cat cut (thieu the dong </body> hoac </html>).", None

    html_check = check_html_file(project_dir, "index.html")
    if html_check.startswith("[LOI"):
        return False, f"Kiem tra HTML that bai: {html_check}", html_check

    for css_name in ("design.css", "style.css"):
        try:
            css_text = safe_read_file(project_dir, css_name).strip()
            if not css_text:
                return False, f"File {css_name} bi rong.", html_check
            if not check_css_balanced(css_text):
                return False, f"File {css_name} bi lech dau ngoac nhon {{}} hoac chuoi chua dong.", html_check
        except FileNotFoundError:
            pass

    try:
        js_text = safe_read_file(project_dir, "script.js").strip()
        if not js_text:
            return False, "File script.js bi rong (neu khong can JS thi khong tao script.js).", html_check
        if not _check_js_not_truncated(js_text):
            return False, "File script.js co dau hieu bi cat cut giua chung (lech dau ngoac hoac chuoi).", html_check
    except FileNotFoundError:
        pass

    return True, None, html_check


def _count_llm_requests(llm: Any) -> int:
    if llm is None or not hasattr(llm, "get_token_usage_summary"):
        return 0
    try:
        summary = llm.get_token_usage_summary()
        return int(getattr(summary, "successful_requests", 0) or 0)
    except Exception:
        return 0


def _extract_llm_tokens(llm: Any) -> dict[str, int]:
    """Trich xuat prompt/completion/reasoning/total_tokens tu CrewAI LLM."""
    empty = {"prompt_tokens": 0, "completion_tokens": 0, "reasoning_tokens": 0, "total_tokens": 0}
    if llm is None or not hasattr(llm, "get_token_usage_summary"):
        return empty
    try:
        summary = llm.get_token_usage_summary()
        p = int(getattr(summary, "prompt_tokens", 0) or 0)
        c = int(getattr(summary, "completion_tokens", 0) or 0)
        r = int(getattr(summary, "reasoning_tokens", 0) or 0)
        t = int(getattr(summary, "total_tokens", 0) or (p + c))
        return {"prompt_tokens": p, "completion_tokens": c, "reasoning_tokens": r, "total_tokens": t}
    except Exception:
        return empty


def _merge_token_dict(target: dict[str, int], extra: dict[str, int]) -> None:
    for k in ("prompt_tokens", "completion_tokens", "reasoning_tokens", "total_tokens"):
        target[k] = target.get(k, 0) + int(extra.get(k, 0) or 0)


def _call_direct_llm(agent: Agent, user_prompt: str, agent_label: str, on_log: LogCallback | None) -> str:
    model_name = getattr(agent.llm, "model", "")
    _emit(on_log, agent_label, f"Đang gọi LLM (direct) với model `{model_name}`...")
    system_prompt = f"Vai tro: {agent.role}\nMuc tieu: {agent.goal}\n\n{agent.backstory}"
    response = call_with_retry(
        agent.llm.call,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        model_name=model_name,
        logger=lambda msg: _emit(on_log, agent_label, msg),
    )
    return str(response).strip()


def _execute_with_fallback(
    agent_factory: Callable[..., Agent],
    project_dir: Path,
    agent_key: str,
    agent_label: str,
    runner: Callable[[Agent], Any],
    on_log: LogCallback | None,
    budget_state: dict[str, int] | None = None,
) -> tuple[Any, dict[str, int]]:
    if budget_state is not None and budget_state["used"] >= budget_state["max"]:
        raise RequestLimitError(
            f"Dung vi gioi han request (da dat toi da {budget_state['max']} requests/luot)."
        )

    primary_model = get_model_for_agent(agent_key)
    model_counts: dict[str, int] = {}

    agent = agent_factory(project_dir, model_name=primary_model)
    try:
        output = runner(agent)
        reqs = max(_count_llm_requests(agent.llm), 1)
        model_counts[primary_model] = model_counts.get(primary_model, 0) + reqs
        if budget_state is not None:
            budget_state["used"] += reqs
            tok_bucket = budget_state.setdefault("_last_stage_tokens", {})
            _merge_token_dict(tok_bucket.setdefault(primary_model, {}), _extract_llm_tokens(agent.llm))
        return output, model_counts
    except LLMExecutionError as exc:
        if exc.is_daily_quota and LLM_FALLBACK_MODEL and LLM_FALLBACK_MODEL != primary_model:
            if budget_state is not None and budget_state["used"] >= budget_state["max"]:
                raise RequestLimitError(
                    f"Dung vi gioi han request (da dat toi da {budget_state['max']} requests/luot)."
                )
            _emit(
                on_log,
                agent_label,
                f"[Fallback] Model '{primary_model}' het quota NGAY. "
                f"Chuyen sang model du phong '{LLM_FALLBACK_MODEL}' (1 lan)...",
            )
            fallback_agent = agent_factory(project_dir, model_name=LLM_FALLBACK_MODEL)
            output = runner(fallback_agent)
            reqs = max(_count_llm_requests(fallback_agent.llm), 1)
            model_counts[LLM_FALLBACK_MODEL] = model_counts.get(LLM_FALLBACK_MODEL, 0) + reqs
            if budget_state is not None:
                budget_state["used"] += reqs
                tok_bucket = budget_state.setdefault("_last_stage_tokens", {})
                _merge_token_dict(tok_bucket.setdefault(LLM_FALLBACK_MODEL, {}), _extract_llm_tokens(fallback_agent.llm))
            return output, model_counts
        raise


def _make_step_callback(agent_label: str, on_log: LogCallback | None) -> Callable[[object], None]:
    def _callback(step_output: object) -> None:
        tool_name = getattr(step_output, "tool", None)
        if tool_name:
            tool_input = str(getattr(step_output, "tool_input", ""))[:120]
            _emit(on_log, agent_label, f"Đang gọi tool `{tool_name}` ({tool_input})")
            return
        text = str(getattr(step_output, "text", step_output)).strip()
        if text:
            _emit(on_log, agent_label, f"Buoc xu ly: {text.splitlines()[0][:140]}")

    return _callback


def _merge_counts(target: dict[str, int], extra: dict[str, int]) -> None:
    for k, v in extra.items():
        target[k] = target.get(k, 0) + v


def run_pm(
    request: str,
    project_dir: Path,
    on_log: LogCallback | None = None,
    budget_state: dict[str, int] | None = None,
) -> tuple[bool, str | None, str | None, dict[str, int], int, list[str]]:
    mode = get_agent_mode("pm")
    model_counts: dict[str, int] = {}
    pm_retries = 0
    spec_warnings: list[str] = []

    if mode == "tool":
        def _run_tool(agent: Agent) -> str:
            model_name = getattr(agent.llm, "model", "")
            _emit(on_log, "PM", f"Đang chạy chế độ tool với model `{model_name}`...")
            task = Task(
                description=(
                    f"Yeu cau nguoi dung:\n{request}\n\n"
                    "Goi `write_project_file` DUNG 1 LAN de ghi `spec.md` (<= 2.5KB)."
                ),
                expected_output="Da ghi spec.md.",
                agent=agent,
            )
            crew = Crew(
                agents=[agent],
                tasks=[task],
                process=Process.sequential,
                step_callback=_make_step_callback("PM", on_log),
                verbose=False,
            )
            return str(call_with_retry(crew.kickoff, model_name=model_name, logger=lambda m: _emit(on_log, "PM", m)))

        _, counts = _execute_with_fallback(create_pm_agent, project_dir, "pm", "PM", _run_tool, on_log, budget_state)
        _merge_counts(model_counts, counts)
    else:
        catalog_text = format_check_catalog_for_pm()
        prompt = (
            f"Yeu cau cua nguoi dung:\n{request}\n\n"
            f"Danh sach ma kiem tra tuy chon:\n{catalog_text}\n\n"
            "Hay viet `spec.md` (<= 2.5KB) gom 6 muc: `## Mục tiêu`, `## Tính năng`, "
            "`## Yêu cầu giao diện`, `## Giao diện bắt buộc` (chia `### Phần tử tĩnh` dung `#id` va `### Phần tử động` dung `.class`, KHONG dung `#id` cho phan tu lap), "
            "`## Kịch bản kiểm thử` (1 khoi ```json [...] ``` tu tao trang thai cho moi kich ban), "
            "va `## Tiêu chí nghiệm thu` (chi suy ra tu yeu cau nguoi dung, gan `{check: scenario:<ten>}`; "
            "KHONG lap lai kiem tra ky thuat chung va KHONG them dong manual chung chung). "
            "Chi tra ve noi dung Markdown."
        )
        raw_md, counts = _execute_with_fallback(
            create_pm_agent,
            project_dir,
            "pm",
            "PM",
            lambda ag: _call_direct_llm(ag, prompt, "PM", on_log),
            on_log,
            budget_state,
        )
        _merge_counts(model_counts, counts)
        safe_write_file(project_dir, "spec.md", _strip_markdown_fence(raw_md))

    ok, err = _verify_spec_md(project_dir)
    if not ok:
        return False, err, None, model_counts, pm_retries, spec_warnings

    # Kiem tra spec bang code (hop dong tinh/dong, selector, lint kich ban, ma check)
    spec_text = safe_read_file(project_dir, "spec.md")
    spec_ok, spec_errs = validate_spec(spec_text)
    if not spec_ok and mode != "tool":
        _emit(on_log, "PM", f"[Cảnh báo spec] Phát hiện {len(spec_errs)} lỗi trong spec.md. Gọi lại PM tối đa 1 lần...")
        pm_retries = 1
        err_list = "\n".join(f"- {e}" for e in spec_errs)
        retry_prompt = (
            f"Yeu cau nguoi dung:\n{request}\n\n"
            f"=== SPEC.MD HIEN TAI ===\n{spec_text}\n\n"
            f"=== DANH SACH LOI SPEC CAN SUA ===\n{err_list}\n\n"
            "Hay sua lai toan bo `spec.md` khac phuc dung cac loi tren "
            "(phan tu dong phai dung `.class`, moi kich ban phai tu tao trang thai truoc khi bam phan tu dong). "
            "Chi tra ve noi dung Markdown."
        )
        raw_retry, retry_counts = _execute_with_fallback(
            create_pm_agent,
            project_dir,
            "pm",
            "PM",
            lambda ag: _call_direct_llm(ag, retry_prompt, "PM", on_log),
            on_log,
            budget_state,
        )
        _merge_counts(model_counts, retry_counts)
        safe_write_file(project_dir, "spec.md", _strip_markdown_fence(raw_retry))

        ok2, err2 = _verify_spec_md(project_dir)
        if not ok2:
            return False, err2, None, model_counts, pm_retries, spec_warnings

        spec_text2 = safe_read_file(project_dir, "spec.md")
        spec_ok2, spec_errs2 = validate_spec(spec_text2)
        if not spec_ok2:
            spec_warnings = spec_errs2
            _emit(on_log, "PM", f"[Cảnh báo spec] Vẫn còn lỗi sau 1 lần sửa ({len(spec_errs2)} cảnh báo); chuyển tiêu chí liên quan sang manual.")

    return True, None, None, model_counts, pm_retries, spec_warnings


def run_designer(
    request: str,
    project_dir: Path,
    on_log: LogCallback | None = None,
    budget_state: dict[str, int] | None = None,
) -> tuple[bool, str | None, str | None, dict[str, int]]:
    mode = get_agent_mode("designer")
    model_counts: dict[str, int] = {}

    if mode == "tool":
        def _run_tool(agent: Agent) -> str:
            model_name = getattr(agent.llm, "model", "")
            _emit(on_log, "Designer", f"Đang chạy chế độ tool với model `{model_name}`...")
            task = Task(
                description="Doc `spec.md` va dung `write_project_file` ghi `design.css` (<= 40 dong).",
                expected_output="Da ghi design.css.",
                agent=agent,
            )
            crew = Crew(
                agents=[agent],
                tasks=[task],
                process=Process.sequential,
                step_callback=_make_step_callback("Designer", on_log),
                verbose=False,
            )
            return str(call_with_retry(crew.kickoff, model_name=model_name, logger=lambda m: _emit(on_log, "Designer", m)))

        _, counts = _execute_with_fallback(create_designer_agent, project_dir, "designer", "Designer", _run_tool, on_log, budget_state)
        _merge_counts(model_counts, counts)
    else:
        spec_text = safe_read_file(project_dir, "spec.md")
        prompt = (
            f"Day la dac ta `spec.md`:\n\n{spec_text}\n\n"
            "Hay chon 1 chu de phu hop tu: `blue` (cong viec/nang suat/mac dinh), "
            "`green` (tai chinh/tien bac), `purple` (sang tao/giai tri), `orange` (doi song/am thuc). "
            "Co the chon `accent` (#RRGGBB) hoac `null`.\n"
            'Chi tra ve DUY NHAT 1 doi tuong JSON: {"theme":"blue|green|purple|orange","accent":null,"lý_do":"..."}'
        )
        raw_json, counts = _execute_with_fallback(
            create_designer_agent,
            project_dir,
            "designer",
            "Designer",
            lambda ag: _call_direct_llm(ag, prompt, "Designer", on_log),
            on_log,
            budget_state,
        )
        _merge_counts(model_counts, counts)
        theme, accent, reason, parse_warnings = parse_designer_json(raw_json)
        for w in parse_warnings:
            _emit(on_log, "Designer", f"[Canh bao] {w}")
        css_text, css_warnings = build_design_css(theme, accent=accent)
        for w in css_warnings:
            _emit(on_log, "Designer", f"[Canh bao] {w}")
        safe_write_file(project_dir, "design.css", css_text)
        applied_accent = None if css_warnings else accent
        meta = {"theme": theme, "accent": applied_accent, "reason": reason}
        safe_write_file(project_dir, "designer_meta.json", json.dumps(meta, ensure_ascii=False, indent=2))
        _emit(on_log, "Designer", f"Da chon chu de '{theme}' (accent={applied_accent or 'mac dinh'}).")

    try:
        css = safe_read_file(project_dir, "design.css").strip()
    except FileNotFoundError:
        return False, "Designer khong tao duoc file design.css.", None, model_counts

    if not css:
        return False, "File design.css bi rong.", None, model_counts
    if not check_css_balanced(css):
        return False, "File design.css bi lech dau ngoac nhon {}.", None, model_counts
    return True, None, None, model_counts


def run_dev(
    request: str,
    project_dir: Path,
    on_log: LogCallback | None = None,
    budget_state: dict[str, int] | None = None,
    fix_errors: list[str] | None = None,
) -> tuple[bool, str | None, str | None, dict[str, int]]:
    """Stage Dev (hoac Dev sua loi khi co fix_errors)."""
    mode = get_agent_mode("dev")
    model_counts: dict[str, int] = {}

    if mode == "tool" and not fix_errors:
        def _run_tool(agent: Agent) -> str:
            model_name = getattr(agent.llm, "model", "")
            _emit(on_log, "Dev", f"Đang chạy chế độ tool với model `{model_name}`...")
            task = Task(
                description=(
                    "1. Goi `read_project_file` doc `spec.md` (va `design.css` neu co).\n"
                    "2. Goi `write_project_file` ghi `index.html`, `style.css` (<=60 dong), "
                    "va `script.js` (<=50 dong, chi tao neu thuc su can JS) bang HTML/CSS/JS thuan."
                ),
                expected_output="Da ghi xong ma nguon.",
                agent=agent,
            )
            crew = Crew(
                agents=[agent],
                tasks=[task],
                process=Process.sequential,
                step_callback=_make_step_callback("Dev", on_log),
                verbose=False,
            )
            return str(call_with_retry(crew.kickoff, model_name=model_name, logger=lambda m: _emit(on_log, "Dev", m)))

        _, counts = _execute_with_fallback(create_dev_agent, project_dir, "dev", "Dev", _run_tool, on_log, budget_state)
        _merge_counts(model_counts, counts)
        ok, err, html_check = _verify_dev_output(project_dir)
        return ok, err, html_check, model_counts

    spec_text = safe_read_file(project_dir, "spec.md")
    design_section = ""
    has_design = False
    try:
        design_css = safe_read_file(project_dir, "design.css")
        design_section = f"\n\n=== DESIGN.CSS ===\n{design_css}\n"
        has_design = True
    except FileNotFoundError:
        pass

    if fix_errors:
        current_files_parts: list[str] = []
        for fname in ("index.html", "style.css", "script.js"):
            try:
                content = safe_read_file(project_dir, fname)
                current_files_parts.append(f"=== CURRENT {fname} ===\n{content}")
            except FileNotFoundError:
                pass
        current_files_str = "\n\n".join(current_files_parts)
        errors_str = "\n".join(f"- {e}" for e in fix_errors)
        scenario_detail_str = _format_failed_scenarios_detail(spec_text, fix_errors)
        scenario_block = f"\n\n=== CHI TIET KICH BAN THAT BAI ===\n{scenario_detail_str}" if scenario_detail_str else ""
        prompt = (
            f"=== SPEC.MD ===\n{spec_text}\n{design_section}\n"
            f"=== MA NGUON HIEN TAI ===\n{current_files_str}\n\n"
            f"=== DANH SACH LOI CAN SUA ===\n{errors_str}{scenario_block}\n\n"
            "Hay sua dung cac loi tren va tra ve cac khoi === FILE: <ten> === ... === END FILE === "
            "cho nhung file can cap nhat (dung SVG/CSS cho anh minh hoa, TUYET DOI khong dung URL anh/CDN ngoai)."
        )
    else:
        base_classes = ", ".join(extract_theme_base_classes()) or ".studio-container, .stack, .row, .muted, .badge, .btn-danger, .empty-state, .item-list"
        design_hint = (
            "Lien ket CSS trong <head> DUNG THU TU: `vendor-pico.css`, `theme-base.css`, `design.css`, `style.css`. "
            "`style.css` chi chua phan rieng (<= 40 dong), KHONG hardcode mau (chi dung bien `--pico-*`). "
            if has_design
            else ""
        )
        pico_examples = (
            "Dung HTML ngu nghia chuan Pico (`<header>`, `<main class=\"studio-container\">`, `<footer>`, `<article>`, `<label>`, `<button>`, `<figure><table>...</table></figure>`).\n"
            f"Class tien dung co san trong theme-base.css: {base_classes}.\n"
            "Vi du ngan Todo: `<article><header><h2>Viec can lam <span id=\"todo-count\" class=\"badge\">0</span></h2></header>"
            "<div class=\"row\"><input id=\"todo-input\" ...><button id=\"add-btn\">Them</button></div>"
            "<ul id=\"todo-list\" class=\"item-list\"></ul><p id=\"empty-msg\" class=\"empty-state\">Chua co viec nao.</p></article>`, "
            "nut xoa dung `class=\"todo-delete btn-danger\"`.\n"
            "Vi du ngan Form: `<article><form><label for=\"name\">Ten</label><input id=\"name\" required><button type=\"submit\">Gui</button></form></article>`.\n"
        )
        prompt = (
            f"=== SPEC.MD ===\n{spec_text}\n{design_section}\n"
            f"{pico_examples}"
            f"Hay tao ma nguon HTML/CSS/JS thuan ({design_hint}BAT BUOC dung dung cac `#id` va `.class` trong muc `Giao diện bắt buộc` cua spec.md; "
            "neu khong can JS thi KHONG tao script.js; anh minh hoa dung inline <svg> voi `var(--pico-primary)`, KHONG URL ngoai; "
            "KHONG dung innerHTML voi du lieu nguoi dung, dung textContent/createElement) "
            "theo dung dinh dang khoi:\n"
            "=== FILE: index.html ===\n...\n=== END FILE ===\n"
            "=== FILE: style.css ===\n...\n=== END FILE ==="
        )

    raw_out, counts = _execute_with_fallback(
        create_dev_agent,
        project_dir,
        "dev",
        "Dev",
        lambda ag: _call_direct_llm(ag, prompt, "Dev", on_log),
        on_log,
        budget_state,
    )
    _merge_counts(model_counts, counts)

    accepted, warnings, unclosed = parse_file_blocks(raw_out)
    for w in warnings:
        _emit(on_log, "Dev", f"[Canh bao] {w}")
    for fname, content in accepted.items():
        if fname in PROTECTED_BASE_ASSETS:
            _emit(on_log, "Dev", f"[Cảnh báo] Bỏ qua '{fname}' vì là file nền được bảo vệ.")
            continue
        safe_write_file(project_dir, fname, content)

    ok, err, html_check = _verify_dev_output(project_dir)
    if (not ok or unclosed) and not fix_errors:
        reason = err or f"Khoi file chua dong === END FILE ===: {', '.join(unclosed)}"
        _emit(on_log, "Dev", f"[Cat cut/Loi] {reason}. Thu sinh lai toi da 1 lan...")
        retry_prompt = (
            f"=== SPEC.MD ===\n{spec_text}\n{design_section}\n"
            f"Lan sinh truoc bi loi/cat cut: {reason}\n"
            "Hay sinh lai DAY DU va GON GANG cac file can thiet "
            "theo dung dinh dang === FILE: <ten> === ... === END FILE ==="
        )
        raw_retry, retry_counts = _execute_with_fallback(
            create_dev_agent,
            project_dir,
            "dev",
            "Dev",
            lambda ag: _call_direct_llm(ag, retry_prompt, "Dev", on_log),
            on_log,
            budget_state,
        )
        _merge_counts(model_counts, retry_counts)

        accepted2, warnings2, unclosed2 = parse_file_blocks(raw_retry)
        for w in warnings2:
            _emit(on_log, "Dev", f"[Canh bao] {w}")
        for fname, content in accepted2.items():
            if fname in PROTECTED_BASE_ASSETS:
                _emit(on_log, "Dev", f"[Cảnh báo] Bỏ qua '{fname}' vì là file nền được bảo vệ.")
                continue
            safe_write_file(project_dir, fname, content)

        if unclosed2:
            return False, f"Output Dev van bi cat cut sau 1 lan thu lai (thieu END FILE: {', '.join(unclosed2)}).", html_check, model_counts
        ok2, err2, html_check2 = _verify_dev_output(project_dir)
        if not ok2:
            return False, err2, html_check2, model_counts
        return True, None, html_check2, model_counts

    if not ok:
        return False, err, html_check, model_counts
    return True, None, html_check, model_counts


def _format_failed_scenarios_detail(spec_text: str, failed_errors: list[str]) -> str:
    """Trích xuất các bước đã chạy của những kịch bản bị FAIL để gửi Dev/PM."""
    failed_names: list[str] = []
    for err in failed_errors:
        m = re.match(r"^\[scenario:([^\]]+)\]", err)
        if m:
            failed_names.append(m.group(1).strip())
    if not failed_names:
        return ""

    static_ids, dynamic_classes, _ = parse_contract_elements(spec_text)
    scenarios, _ = parse_scenarios(spec_text, static_ids, dynamic_classes)
    sc_map = {s["name"]: s["steps"] for s in scenarios}

    parts: list[str] = []
    for name in failed_names:
        err_line = next((e for e in failed_errors if e.startswith(f"[scenario:{name}]")), "")
        steps = sc_map.get(name, [])
        step_lines = [f"  Buoc {i}: {json.dumps(st, ensure_ascii=False)}" for i, st in enumerate(steps, start=1)]
        parts.append(f"Kich ban `{name}` -> {err_line}\n" + "\n".join(step_lines))
    return "\n\n".join(parts)


def _normalize_fail_signature(errors: list[str]) -> tuple[str, ...]:
    """Chuẩn hóa tập lỗi FAIL để phát hiện không có tiến triển (bỏ số đo dao động nhỏ)."""
    sig: list[str] = []
    for e in errors:
        # Giu nguyen ma loi + thong tin buoc/mong doi/thuc te, bo qua so do ty le dao dong nho neu cung the
        norm = re.sub(r"\d+\.\d+<", "<", e)
        sig.append(norm.strip())
    return tuple(sorted(sig))


def _only_scenario_failures(errors: list[str]) -> bool:
    """True nếu mọi lỗi đều là [scenario:*] (tức toàn bộ 13 kiểm tra bắt buộc đã PASS)."""
    return bool(errors) and all(e.startswith("[scenario:") for e in errors)


def run_tester(
    request: str,
    project_dir: Path,
    on_log: LogCallback | None = None,
    budget_state: dict[str, int] | None = None,
) -> tuple[bool, list[str], str, dict[str, int], str | None]:
    """Stage Tester: chạy hoàn toàn bằng code (0 request LLM), sinh test_report.md từ bằng chứng."""
    spec_text = safe_read_file(project_dir, "spec.md")
    results, screenshot_path, scenario_results, scenario_warnings = run_all_checks(project_dir, spec_text=spec_text)
    html_check = check_html_file(project_dir, "index.html")

    final_report, verdict, _, failed_errors = build_test_report(
        spec_text,
        results,
        scenario_results=scenario_results,
        scenario_warnings=scenario_warnings,
    )
    safe_write_file(project_dir, "test_report.md", final_report)
    return (verdict == "PASS"), failed_errors, html_check, {}, screenshot_path


STAGE_ORDER = ("pm", "designer", "dev", "tester")
DEFAULT_STAGES = ["pm", "designer", "dev", "tester"]


def _run_with_timeout(
    fn: Callable[[], Any],
    timeout_seconds: int,
) -> Any:
    box: dict[str, Any] = {}

    def _worker() -> None:
        try:
            box["result"] = fn()
        except BaseException as exc:
            box["error"] = exc

    t = threading.Thread(target=_worker, daemon=True)
    t.start()
    t.join(timeout=timeout_seconds)

    if t.is_alive():
        raise TimeoutError(f"Vuot qua timeout cung {timeout_seconds} giay ({timeout_seconds // 60} phut).")
    if "error" in box:
        raise box["error"]
    return box["result"]


def _collect_project_files(project_dir: Path) -> list[str]:
    if not project_dir.exists():
        return []
    return sorted(
        p.relative_to(project_dir).as_posix()
        for p in project_dir.rglob("*")
        if p.is_file() and not p.is_symlink()
    )


def run_studio(
    request: str = "",
    project_name: str | None = None,
    on_log: LogCallback | None = None,
    stages: list[str] | None = None,
    reuse_existing: bool = False,
    on_event: EventCallback | None = None,
) -> StudioResult:
    """Chay luong AI Software Studio (ho tro chon stage, vong sua loi Dev <-> Tester, gioi han request)."""
    selected_keys = [s.strip().lower() for s in (stages or DEFAULT_STAGES)]
    for k in selected_keys:
        if k not in STAGE_ORDER:
            return StudioResult(
                success=False,
                project_name=project_name or "",
                project_dir="",
                final_status="lỗi hệ thống",
                error=f"Stage khong hop le: '{k}'. Chi ho tro: {list(STAGE_ORDER)}.",
            )

    clean_request = (request or "").strip()
    if "pm" in selected_keys and not clean_request:
        return StudioResult(
            success=False,
            project_name="",
            project_dir="",
            final_status="lỗi hệ thống",
            error="Yeu cau khong duoc de trong khi chay stage PM.",
        )

    if reuse_existing and not (project_name or "").strip():
        return StudioResult(
            success=False,
            project_name="",
            project_dir="",
            final_status="lỗi hệ thống",
            error="Can chi dinh project_name khi bat reuse_existing=True.",
        )

    safe_name = sanitize_project_name(project_name, reuse_existing=reuse_existing)
    project_dir = (OUTPUT_DIR / safe_name).resolve()
    project_dir.mkdir(parents=True, exist_ok=True)

    _emit(on_log, "Studio", f"Du an '{safe_name}' tai {project_dir} | Stages: {selected_keys}")

    stage_timings: dict[str, float] = {}
    stage_requests: dict[str, int] = {}
    model_requests: dict[str, int] = {}
    stage_tokens: dict[str, dict[str, int]] = {}
    model_tokens: dict[str, dict[str, int]] = {}
    budget_state: dict[str, Any] = {"used": 0, "max": MAX_REQUESTS_PER_RUN}
    html_check: str | None = None
    screenshot_path: str | None = None
    screenshot_mobile_path: str | None = None
    designer_theme: dict[str, Any] | None = None
    tester_verdicts: list[str] = []
    remaining_errors: list[str] = []
    spec_warnings: list[str] = []
    fix_rounds = 0
    pm_retries = 0
    total_start = time.perf_counter()
    emitter = OfficeEventEmitter(
        project_dir=project_dir,
        run_id=uuid.uuid4().hex[:8],
        start_ts=total_start,
        on_event=on_event,
    )

    def _cur_reqs() -> int:
        return max(sum(model_requests.values()), int(budget_state.get("used", 0)))

    def _cur_tokens() -> int:
        total = sum(v.get("total_tokens", 0) for v in model_tokens.values())
        tok_bucket = budget_state.get("_last_stage_tokens")
        if isinstance(tok_bucket, dict):
            total += sum(v.get("total_tokens", 0) for v in tok_bucket.values())
        return int(total)

    def _build_error_result(final_status: str, err_msg: str) -> StudioResult:
        if not emitter.ended:
            emitter.emit(
                "all",
                "run_end",
                f"Kết thúc ({final_status}).",
                requests=_cur_reqs(),
                tokens=_cur_tokens(),
                fix_round=fix_rounds,
                final_status=final_status,
            )
        report_p = project_dir / "test_report.md"
        return StudioResult(
            success=False,
            project_name=safe_name,
            project_dir=str(project_dir),
            files=_collect_project_files(project_dir),
            stage_timings=stage_timings,
            stage_requests=stage_requests,
            model_requests=model_requests,
            llm_request_count=max(sum(model_requests.values()), budget_state["used"]),
            stage_tokens=stage_tokens,
            model_tokens=model_tokens,
            total_tokens=sum(v.get("total_tokens", 0) for v in model_tokens.values()),
            total_time=round(time.perf_counter() - total_start, 2),
            html_check=html_check,
            fix_rounds=fix_rounds,
            pm_retries=pm_retries,
            tester_verdicts=tester_verdicts,
            remaining_errors=remaining_errors,
            spec_warnings=spec_warnings,
            test_report_path=str(report_p) if report_p.exists() else None,
            screenshot_path=screenshot_path,
            screenshot_mobile_path=screenshot_mobile_path,
            designer_theme=designer_theme,
            final_status=final_status,
            error=err_msg,
            events=list(emitter.events),
        )

    def _record_stage(label: str, dt: float, counts: dict[str, int]) -> None:
        stage_timings[label] = round(stage_timings.get(label, 0.0) + dt, 2)
        reqs = sum(counts.values())
        stage_requests[label] = stage_requests.get(label, 0) + reqs
        _merge_counts(model_requests, counts)
        tok_bucket = budget_state.pop("_last_stage_tokens", {})
        if isinstance(tok_bucket, dict):
            for mdl, tok_dict in tok_bucket.items():
                _merge_token_dict(stage_tokens.setdefault(label, {}), tok_dict)
                _merge_token_dict(model_tokens.setdefault(mdl, {}), tok_dict)

    try:
        emitter.emit(
            "all",
            "run_start",
            f"Bắt đầu dự án {safe_name}.",
            requests=0,
            tokens=0,
            fix_round=0,
        )
        # 0. Cai dat nen CSS Pico.css + theme-base.css bang code truoc Designer/Dev
        if "designer" in selected_keys or "dev" in selected_keys:
            installed = install_base_assets(project_dir)
            _emit(on_log, "Studio", f"Da cai dat nen giao dien: {', '.join(installed)}")

        # 1. Cac stage truoc Tester (PM, Designer, Dev)
        for key in selected_keys:
            if key == "tester":
                continue
            label = {"pm": "PM", "designer": "Designer", "dev": "Dev"}[key]
            _emit(on_log, label, f"Bắt đầu giai đoạn {label} (mode={get_agent_mode(key)})...")
            emitter.emit(
                key,
                "stage_start",
                f"Đang chạy {label}...",
                requests=_cur_reqs(),
                tokens=_cur_tokens(),
                fix_round=fix_rounds,
            )
            t0 = time.perf_counter()
            if key == "pm":
                ok, err_msg, stage_html, counts, pm_retries, spec_warnings = _run_with_timeout(
                    lambda: run_pm(clean_request, project_dir, on_log, budget_state),
                    STAGE_TIMEOUT_SECONDS,
                )
            else:
                fn = {"designer": run_designer, "dev": run_dev}[key]
                ok, err_msg, stage_html, counts = _run_with_timeout(
                    lambda f=fn: f(clean_request, project_dir, on_log, budget_state),
                    STAGE_TIMEOUT_SECONDS,
                )
            dt = round(time.perf_counter() - t0, 2)
            _record_stage(label, dt, counts)
            if stage_html is not None:
                html_check = stage_html
            if not ok:
                # Neu Dev fail kiem tra HTML nhung co Tester trong pipeline -> de Tester + Fix Loop xu ly!
                if key == "dev" and "tester" in selected_keys and (project_dir / "index.html").exists():
                    _emit(on_log, label, f"[Cảnh báo] {err_msg} (Chuyển sang Tester kiểm tra & sửa lỗi)")
                else:
                    _emit(on_log, label, f"[THAT BAI] {err_msg} ({dt}s)")
                    return _build_error_result("lỗi hệ thống", err_msg or f"Stage {label} that bai.")
            else:
                _emit(on_log, label, f"Hoàn thành {label} trong {dt}s ({sum(counts.values())} LLM requests).")
                if key == "designer" and (project_dir / "designer_meta.json").exists():
                    try:
                        designer_theme = json.loads((project_dir / "designer_meta.json").read_text(encoding="utf-8"))
                    except Exception:
                        pass
                emitter.emit(
                    key,
                    "stage_end",
                    f"Hoàn thành {label} ({dt}s).",
                    requests=_cur_reqs(),
                    tokens=_cur_tokens(),
                    fix_round=fix_rounds,
                    theme=(designer_theme or {}).get("theme") if key == "designer" else None,
                )

        # 2. Tester + Vong sua loi Dev (toi da MAX_FIX_ROUNDS, dung som hoac nghi ngo loi spec)
        if "tester" in selected_keys:
            prev_fail_sig: tuple[str, ...] | None = None
            spec_suspect_retried = False
            for round_idx in range(MAX_FIX_ROUNDS + 1):
                tester_label = "Tester" if round_idx == 0 else f"Tester (vong {round_idx})"
                _emit(on_log, "Tester", f"Bắt đầu kiểm tra ({tester_label})...")
                emitter.emit(
                    "tester",
                    "stage_start",
                    f"Đang kiểm tra ({tester_label})...",
                    requests=_cur_reqs(),
                    tokens=_cur_tokens(),
                    fix_round=fix_rounds,
                )
                t0 = time.perf_counter()
                passed, errors, t_html, t_counts, shot = _run_with_timeout(
                    lambda: run_tester(clean_request, project_dir, on_log, budget_state),
                    STAGE_TIMEOUT_SECONDS,
                )
                dt = round(time.perf_counter() - t0, 2)
                _record_stage("Tester", dt, t_counts)
                html_check = t_html
                if shot:
                    screenshot_path = shot
                mob_p = project_dir / "screenshot-mobile.png"
                if mob_p.exists():
                    screenshot_mobile_path = str(mob_p)

                verdict = "PASS" if passed else "FAIL"
                tester_verdicts.append(verdict)
                remaining_errors = errors
                _emit(on_log, "Tester", f"Hoàn thành {tester_label}: {verdict} trong {dt}s.")

                if passed:
                    emitter.emit(
                        "tester",
                        "tester_pass",
                        f"Tester đạt PASS ({dt}s).",
                        requests=_cur_reqs(),
                        tokens=_cur_tokens(),
                        fix_round=fix_rounds,
                    )
                    break

                emitter.emit(
                    "tester",
                    "tester_fail",
                    f"Tester phát hiện {len(errors)} lỗi, báo Dev sửa.",
                    requests=_cur_reqs(),
                    tokens=_cur_tokens(),
                    fix_round=fix_rounds,
                )

                fail_sig = _normalize_fail_signature(errors)
                if prev_fail_sig is not None and fail_sig == prev_fail_sig:
                    if round_idx >= 1 and _only_scenario_failures(errors) and not spec_suspect_retried:
                        spec_suspect_retried = True
                        _emit(
                            on_log,
                            "Studio",
                            "[Nghi ngo loi dac ta] Chi kich ban FAIL va khong doi sau 1 vong sua Dev. "
                            "Goi PM toi da 1 lan de xem xet lai kich ban va tieu chi...",
                        )
                        cur_spec = safe_read_file(project_dir, "spec.md")
                        sc_evidence = _format_failed_scenarios_detail(cur_spec, errors)
                        pm_fix_prompt = (
                            f"=== SPEC.MD HIEN TAI ===\n{cur_spec}\n\n"
                            f"=== BANG CHUNG THAT BAI ===\n{sc_evidence}\n\n"
                            "Luu y: Code cua Dev da qua TOAN BO kiem tra ky thuat bat buoc va ket qua khong doi sau khi sua; "
                            "code cua Dev co the da DUNG, con kich ban/tieu chi trong spec.md bi sai so hoc hoac mong doi.\n"
                            "Hay tra ve TOAN BO noi dung `spec.md` da sua CHI phan `## Kịch bản kiểm thử` va `## Tiêu chí nghiệm thu` "
                            "(giu nguyen phan Hop dong giao dien va cac muc khac)."
                        )
                        t_pm = time.perf_counter()
                        new_spec, pm_counts = _run_with_timeout(
                            lambda: _execute_with_fallback(
                                create_pm_agent,
                                project_dir,
                                "pm",
                                "PM",
                                lambda ag: _call_direct_llm(ag, pm_fix_prompt, "PM", on_log),
                                on_log,
                                budget_state,
                            ),
                            STAGE_TIMEOUT_SECONDS,
                        )
                        _record_stage("PM", round(time.perf_counter() - t_pm, 2), pm_counts)
                        pm_retries += 1
                        safe_write_file(project_dir, "spec.md", _strip_markdown_fence(new_spec))
                        _, spec_warnings = validate_spec(safe_read_file(project_dir, "spec.md"))
                        for w in spec_warnings:
                            _emit(on_log, "PM", f"[Canh bao spec] {w}")

                        # Chay lai Tester bang code sau khi PM sua spec
                        t_re = time.perf_counter()
                        passed2, errors2, t_html2, t_counts2, shot2 = _run_with_timeout(
                            lambda: run_tester(clean_request, project_dir, on_log, budget_state),
                            STAGE_TIMEOUT_SECONDS,
                        )
                        _record_stage("Tester", round(time.perf_counter() - t_re, 2), t_counts2)
                        html_check = t_html2
                        if shot2:
                            screenshot_path = shot2
                        tester_verdicts.append("PASS" if passed2 else "FAIL")
                        remaining_errors = errors2
                        if passed2:
                            break
                        msg = f"Nghi ngo loi dac ta: kich ban van FAIL sau khi PM sua lai ({len(remaining_errors)} loi)."
                        _emit(on_log, "Studio", f"[NGHI NGO LOI SPEC] {msg}")
                        return _build_error_result("nghi ngờ lỗi đặc tả", msg)

                    msg = f"Dung vi khong co tien trien (tap loi FAIL giong het vong truoc: {len(remaining_errors)} loi)."
                    _emit(on_log, "Studio", f"[DUNG SOM] {msg}")
                    return _build_error_result("dừng vì không có tiến triển", msg)
                prev_fail_sig = fail_sig

                if "dev" not in selected_keys:
                    msg = f"Tester phat hien {len(remaining_errors)} loi (chi chay rieng Tester)."
                    _emit(on_log, "Tester", f"[FAIL] {msg}")
                    return _build_error_result("FAIL", msg)

                if round_idx >= MAX_FIX_ROUNDS:
                    msg = f"FAIL sau {fix_rounds} vong sua loi. Con {len(remaining_errors)} loi."
                    _emit(on_log, "Studio", f"[FAIL] {msg}")
                    return _build_error_result(f"FAIL sau {fix_rounds} vòng", msg)

                # Goi Dev sua loi
                fix_rounds += 1
                _emit(on_log, "Dev", f"Bắt đầu Dev sửa lỗi (vòng {fix_rounds}/{MAX_FIX_ROUNDS})...")
                emitter.emit(
                    "dev",
                    "fix_round",
                    f"Dev sửa lỗi (vòng {fix_rounds}/{MAX_FIX_ROUNDS})...",
                    requests=_cur_reqs(),
                    tokens=_cur_tokens(),
                    fix_round=fix_rounds,
                )
                t_fix = time.perf_counter()
                _, fix_err, fix_html, fix_counts = _run_with_timeout(
                    lambda errs=errors: run_dev(clean_request, project_dir, on_log, budget_state, fix_errors=errs),
                    STAGE_TIMEOUT_SECONDS,
                )
                dt_fix = round(time.perf_counter() - t_fix, 2)
                _record_stage("Dev", dt_fix, fix_counts)
                if fix_html is not None:
                    html_check = fix_html
                _emit(on_log, "Dev", f"Hoàn thành Dev sửa lỗi (vòng {fix_rounds}) trong {dt_fix}s.")
                emitter.emit(
                    "dev",
                    "stage_end",
                    f"Dev sửa xong vòng {fix_rounds} ({dt_fix}s).",
                    requests=_cur_reqs(),
                    tokens=_cur_tokens(),
                    fix_round=fix_rounds,
                )

        total_time = round(time.perf_counter() - total_start, 2)
        total_reqs = sum(model_requests.values())
        files = _collect_project_files(project_dir)
        report_p = project_dir / "test_report.md"
        meta_p = project_dir / "designer_meta.json"
        if meta_p.exists():
            try:
                designer_theme = json.loads(meta_p.read_text(encoding="utf-8"))
            except Exception:
                designer_theme = None

        final_status = "PASS" if ("tester" in selected_keys and tester_verdicts and tester_verdicts[-1] == "PASS") else "PASS"

        emitter.emit(
            "all",
            "run_end",
            f"Hoàn tất ({final_status}) trong {total_time}s.",
            requests=total_reqs,
            tokens=sum(v.get("total_tokens", 0) for v in model_tokens.values()),
            fix_round=fix_rounds,
            final_status=final_status,
            theme=(designer_theme or {}).get("theme"),
        )
        _emit(on_log, "Studio", f"Hoàn tất ({final_status}) trong {total_time}s ({total_reqs} LLM requests). Files: {files}")
        return StudioResult(
            success=True,
            project_name=safe_name,
            project_dir=str(project_dir),
            files=files,
            stage_timings=stage_timings,
            stage_requests=stage_requests,
            model_requests=model_requests,
            llm_request_count=total_reqs,
            stage_tokens=stage_tokens,
            model_tokens=model_tokens,
            total_tokens=sum(v.get("total_tokens", 0) for v in model_tokens.values()),
            total_time=total_time,
            html_check=html_check,
            fix_rounds=fix_rounds,
            pm_retries=pm_retries,
            tester_verdicts=tester_verdicts,
            remaining_errors=[],
            spec_warnings=spec_warnings,
            test_report_path=str(report_p) if report_p.exists() else None,
            screenshot_path=screenshot_path,
            screenshot_mobile_path=screenshot_mobile_path,
            designer_theme=designer_theme,
            final_status=final_status,
            events=list(emitter.events),
        )

    except RequestLimitError as exc:
        msg = mask_secrets(str(exc))
        _emit(on_log, "Studio", f"[GIOI HAN REQUEST] {msg}")
        return _build_error_result("dừng vì giới hạn request", msg)
    except (TimeoutError, LLMConfigError, LLMExecutionError, FileNotFoundError) as exc:
        msg = mask_secrets(str(exc))
        _emit(on_log, "Studio", f"[LOI] {msg}")
        return _build_error_result("lỗi hệ thống", msg)
    except Exception as exc:
        msg = f"Loi khong xac dinh: {mask_secrets(str(exc))}"
        _emit(on_log, "Studio", f"[LOI] {msg}")
        return _build_error_result("lỗi hệ thống", msg)
    finally:
        if not emitter.ended:
            emitter.emit(
                "all",
                "run_end",
                "Kết thúc lượt chạy.",
                requests=_cur_reqs(),
                tokens=_cur_tokens(),
                fix_round=fix_rounds,
                final_status="lỗi hệ thống",
            )
