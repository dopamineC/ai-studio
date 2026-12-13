"""Danh sach ma kiem tra co dinh, hop dong giao dien tinh/dong va thuc thi kich ban hanh vi."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from bs4 import BeautifulSoup

from config import TESTER_USE_BROWSER, mask_secrets
from tools.file_tool import resolve_safe_path, safe_read_file
from tools.run_tool import check_css_balanced, check_html_file

CHECK_CATALOG: dict[str, str] = {
    "has_illustration": "(Tùy chọn, chỉ dùng khi yêu cầu có hình) Có ít nhất 1 hình minh họa hiển thị được",
    "has_link": "(Tùy chọn, chỉ dùng khi yêu cầu có liên kết) Có ít nhất 1 liên kết <a> với href không rỗng",
    "contract_ids_present": "Mọi #id phần tử tĩnh trong Giao diện bắt buộc đều tồn tại trong index.html",
    "no_duplicate_ids": "Không có id bị trùng lặp trong DOM",
    "no_external_resources": "Không tải tài nguyên ngoài (img/script/link/iframe/CSS url() trỏ http(s):// hoặc //)",
    "no_console_errors": "Không có lỗi console/JS trên trình duyệt",
    "no_failed_requests": "Không có request tài nguyên thất bại khi tải trang",
    "no_hscroll_320": "Không bị cuộn ngang ở viewport mobile 320px",
    "no_hscroll_1280": "Không bị cuộn ngang ở viewport desktop 1280px",
    "contrast_ok": "Độ tương phản chữ chính, nút chính và liên kết đạt chuẩn (chữ thường >= 4.5, chữ lớn >= 3) ở 375px & 1280px (sáng & tối)",
    "html_valid": "File index.html tồn tại, không rỗng, có thẻ html và body",
    "css_balanced": "Các file CSS (design.css, style.css) không rỗng và cân bằng ngoặc {}",
    "js_syntax_ok": "Nếu có script.js thì cú pháp JS hợp lệ (không rỗng, cân bằng ngoặc, node --check)",
    "no_unsafe_dom": "Không dùng innerHTML/outerHTML/insertAdjacentHTML/document.write với biến hoặc eval/new Function",
    "links_work_local": "Mọi tài nguyên cục bộ được tham chiếu (CSS/JS/ảnh) đều tồn tại trong dự án",
    "manual": "Tiêu chí cần người xem thủ công (chỉ dùng khi không có kịch bản hay mã phù hợp)",
}

MANDATORY_CHECKS: tuple[str, ...] = (
    "html_valid",
    "contract_ids_present",
    "no_duplicate_ids",
    "no_external_resources",
    "links_work_local",
    "css_balanced",
    "js_syntax_ok",
    "no_unsafe_dom",
    "no_console_errors",
    "no_failed_requests",
    "no_hscroll_320",
    "no_hscroll_1280",
    "contrast_ok",
)

ALLOWED_ACTIONS = {"fill", "click", "press"}
ALLOWED_EXPECTS = {"count", "text_contains", "text_equals", "visible", "hidden"}
MAX_SCENARIOS = 8
MAX_STEPS_PER_SCENARIO = 12
STEP_TIMEOUT_MS = 3000
SCENARIOS_TOTAL_TIMEOUT_S = 25.0

_CHECK_TAG_RE = re.compile(r"\{check:\s*([a-zA-Z0-9_:-]+)\s*\}\s*$")
_ID_TOKEN_RE = re.compile(r"#([a-zA-Z][a-zA-Z0-9_-]*)")
_CLASS_TOKEN_RE = re.compile(r"\.([a-zA-Z][a-zA-Z0-9_-]*)")
_NTH_CHILD_RE = re.compile(r":nth-child\(\s*\d+\s*\)")
_SAFE_PART_RE = re.compile(
    r"^(?:[a-zA-Z][a-zA-Z0-9_-]*)?(?:#[a-zA-Z][a-zA-Z0-9_-]*|\.[a-zA-Z][a-zA-Z0-9_-]*)*(?::(?:first-child|last-child|nth-child\(\s*\d+\s*\)))?$"
)
_FORBIDDEN_SELECTOR_SUBSTRS = (
    ";", "[", "]", "<", "{", "}", "javascript:", "http://", "https://", "eval", "script", "\n", "\r", "\"", "'"
)


@dataclass(frozen=True)
class CheckResult:
    """Kết quả đo của đúng một mã kiểm tra."""

    code: str
    passed: bool | None
    value: str
    detail: str = ""


def parse_css_rgb(rgb_str: str) -> tuple[int, int, int] | None:
    """Chuyển chuỗi 'rgb(r, g, b)' hoặc 'rgba(r, g, b, a)' từ getComputedStyle sang tuple RGB."""
    m = re.match(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)", rgb_str.strip())
    if not m:
        return None
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def contrast_ratio_rgb(rgb1: tuple[int, int, int], rgb2: tuple[int, int, int]) -> float:
    """Tính tỷ lệ tương phản WCAG 2.1 giữa 2 màu RGB."""
    def _lum(rgb: tuple[int, int, int]) -> float:
        lin = [
            (c / 255.0) / 12.92 if (c / 255.0) <= 0.03928 else (((c / 255.0) + 0.055) / 1.055) ** 2.4
            for c in rgb
        ]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

    l1, l2 = _lum(rgb1), _lum(rgb2)
    return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)


def format_check_catalog_for_pm() -> str:
    lines = [f"- `{code}`: {desc}" for code, desc in CHECK_CATALOG.items()]
    lines.append("- `scenario:<tên_kịch_bản>`: Kiểm tra hành vi thực tế theo kịch bản JSON đã định nghĩa")
    return "\n".join(lines)


def _extract_section(spec_text: str, heading_keyword: str) -> str:
    lines = spec_text.splitlines()
    capture = False
    buf: list[str] = []
    target = heading_keyword.lower()
    for line in lines:
        s = line.strip()
        if s.startswith("## "):
            if capture:
                break
            if target in s.lower():
                capture = True
            continue
        if capture:
            buf.append(line)
    return "\n".join(buf).strip()


def parse_contract_elements(spec_text: str) -> tuple[list[str], list[str], list[str]]:
    """Tách Phần tử tĩnh (#id) và Phần tử động (.class) trong ## Giao diện bắt buộc."""
    section = _extract_section(spec_text, "giao diện bắt buộc") or _extract_section(spec_text, "giao dien bat buoc")
    if not section:
        return [], [], []

    static_ids: list[str] = []
    dynamic_classes: list[str] = []
    errors: list[str] = []
    mode = "static"

    for raw in section.splitlines():
        s = raw.strip()
        low = s.lower()
        if not s:
            continue
        if "phần tử động" in low or "phan tu dong" in low or low.startswith("### động"):
            mode = "dynamic"
            continue
        if "phần tử tĩnh" in low or "phan tu tinh" in low or low.startswith("### tĩnh"):
            mode = "static"
            continue

        # Chỉ xét dòng khai báo danh sách (bắt đầu bằng - hoặc *)
        if not s.startswith(("-", "*")):
            continue

        # Lấy phần trước dấu ':' để biết phần tử đang khai báo
        head = s.split(":", 1)[0]
        if mode == "dynamic":
            id_in_dyn = _ID_TOKEN_RE.findall(head)
            if id_in_dyn:
                errors.append(
                    f"Phần tử động không được dùng #id (phải dùng .class): #{id_in_dyn[0]}"
                )
            for cls in _CLASS_TOKEN_RE.findall(head):
                if cls not in dynamic_classes:
                    dynamic_classes.append(cls)
        else:
            # Nếu dòng tĩnh ghi chú "(tạo động" thì cũng nhắc dùng .class
            if "tạo động" in low or "tao dong" in low or "lặp lại" in low:
                id_in_head = _ID_TOKEN_RE.findall(head)
                if id_in_head:
                    errors.append(
                        f"Phần tử tạo động/lặp lại không được dùng #id (phải dùng .class ở mục Phần tử động): #{id_in_head[0]}"
                    )
                    continue
            for cid in _ID_TOKEN_RE.findall(head):
                if cid not in static_ids:
                    static_ids.append(cid)
            for cls in _CLASS_TOKEN_RE.findall(head):
                if cls not in dynamic_classes:
                    dynamic_classes.append(cls)

    return static_ids, dynamic_classes, errors


def parse_contract_ids(spec_text: str) -> list[str]:
    static_ids, _, _ = parse_contract_elements(spec_text)
    return static_ids


def is_safe_contract_selector(
    target: str,
    static_ids: list[str],
    dynamic_classes: list[str] | None = None,
) -> bool:
    """Cho phép id, class, tag, khoảng trắng, '>', :first-child, :last-child, :nth-child(số); bắt đầu bằng id/class trong hợp đồng."""
    if not isinstance(target, str):
        return False
    cleaned = target.strip()
    if not cleaned:
        return False

    low = cleaned.lower()
    if any(bad in low for bad in _FORBIDDEN_SELECTOR_SUBSTRS):
        return False

    # Kiểm tra dấu ngoặc đơn: chỉ cho phép bên trong :nth-child(<số>)
    without_nth = _NTH_CHILD_RE.sub("", cleaned)
    if "(" in without_nth or ")" in without_nth or ":" in without_nth.replace(":first-child", "").replace(":last-child", ""):
        return False

    # Tách theo '>' hoặc khoảng trắng thành các token đơn
    normalized = re.sub(r"\s*>\s*", " > ", cleaned)
    tokens = [t for t in normalized.split() if t != ">"]
    if not tokens:
        return False

    for tok in tokens:
        if not _SAFE_PART_RE.match(tok):
            return False

    # Điều kiện: selector phải BẮT ĐẦU bằng #id hoặc .class nằm trong hợp đồng
    dyn_set = set(dynamic_classes or [])
    id_set = set(static_ids)
    first_tok = tokens[0]
    if first_tok.startswith("#"):
        first_id = _ID_TOKEN_RE.match(first_tok)
        if not first_id or first_id.group(1) not in id_set:
            return False
    elif first_tok.startswith("."):
        first_cls = _CLASS_TOKEN_RE.match(first_tok)
        if not first_cls or first_cls.group(1) not in dyn_set:
            return False
    else:
        return False

    # Mọi #id xuất hiện trong selector phải nằm trong hợp đồng
    for cid in _ID_TOKEN_RE.findall(cleaned):
        if cid not in id_set:
            return False

    return True


def _check_dynamic_interaction_lint(
    name: str,
    steps: list[dict[str, Any]],
    dynamic_classes: list[str],
) -> str | None:
    """Cảnh báo nếu bước tương tác (click/press) đầu tiên nhắm vào phần tử động mà chưa có bước tạo trạng thái trước đó."""
    dyn_set = set(dynamic_classes)
    has_prior_create = False
    for idx, step in enumerate(steps, start=1):
        if "do" not in step:
            continue
        act = step["do"]
        target = str(step.get("target", ""))
        targets_dynamic = any(cls in dyn_set for cls in _CLASS_TOKEN_RE.findall(target)) or (" li " in f" {target} ")
        if idx == 1 and act in ("click", "press") and targets_dynamic and not has_prior_create:
            return (
                f"Kịch bản '{name}' bấm vào phần tử động ('{target}') ở bước 1 "
                "khi trang mới tải lại chưa có bước tạo dữ liệu trước đó."
            )
        if act in ("fill", "click"):
            has_prior_create = True
    return None


def _check_weak_text_contains_lint(name: str, steps: list[dict[str, Any]]) -> str | None:
    """Cảnh báo nếu dùng text_contains với chỉ 1-2 chữ số ngắn (dễ bỏ sót lỗi như '10' chứa '1')."""
    for idx, step in enumerate(steps, start=1):
        if step.get("expect") == "text_contains":
            val = str(step.get("value", "")).strip()
            if re.match(r"^\d{1,2}$", val):
                return (
                    f"Kịch bản '{name}' bước {idx}: dùng 'text_contains' với số ngắn '{val}' dễ bỏ sót lỗi; "
                    "hãy dùng 'text_equals' hoặc cụm chữ đầy đủ."
                )
    return None


def _check_scenario_arithmetic_lint(
    name: str,
    steps: list[dict[str, Any]],
    dynamic_classes: list[str],
) -> str | None:
    """Lint số học kịch bản: kiểm tra expect count == (số lần thêm - số lần xóa) khi mọi lần thêm có fill."""
    dyn_set = set(dynamic_classes)
    adds = 0
    deletes = 0
    has_fill_since_last_add = False
    all_adds_had_fill = True

    for idx, step in enumerate(steps, start=1):
        act = step.get("do")
        if act == "fill":
            has_fill_since_last_add = True
        elif act == "click":
            tgt = str(step.get("target", ""))
            is_dyn_delete = any(cls in dyn_set for cls in _CLASS_TOKEN_RE.findall(tgt)) or bool(
                re.search(r"(delete|del|xoa|remove)", tgt, re.IGNORECASE)
            )
            if is_dyn_delete:
                deletes += 1
            elif tgt.startswith("#") and (
                has_fill_since_last_add or re.search(r"(add|them|submit|create)", tgt, re.IGNORECASE)
            ):
                if has_fill_since_last_add:
                    adds += 1
                    has_fill_since_last_add = False
                else:
                    all_adds_had_fill = False
        elif step.get("expect") == "count" and all_adds_had_fill and (adds > 0 or deletes > 0):
            expected_count = max(0, adds - deletes)
            if "equals" in step and int(step["equals"]) != expected_count:
                return (
                    f"Kịch bản '{name}' bước {idx}: logic số học không khớp "
                    f"(thêm {adds}, xóa {deletes} -> còn {expected_count}, nhưng expect count equals={step['equals']})."
                )
    return None


def parse_scenarios(
    spec_text: str,
    static_ids: list[str],
    dynamic_classes: list[str] | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Đọc, kiểm tra an toàn selector/action và lint kịch bản JSON trong ## Kịch bản kiểm thử."""
    section = _extract_section(spec_text, "kịch bản kiểm thử") or _extract_section(spec_text, "kich ban kiem thu")
    if not section:
        return [], []

    fence_m = re.search(r"```(?:json)?\s*\n(.*?)\n```", section, flags=re.DOTALL | re.IGNORECASE)
    raw_json = fence_m.group(1).strip() if fence_m else section.strip()
    if not raw_json:
        return [], []

    warnings: list[str] = []
    try:
        parsed = json.loads(raw_json)
    except Exception as exc:
        return [], [f"JSON kịch bản kiểm thử không hợp lệ: {exc}"]

    if isinstance(parsed, dict) and isinstance(parsed.get("scenarios"), list):
        items = parsed["scenarios"]
    elif isinstance(parsed, list):
        items = parsed
    else:
        return [], ["Kịch bản kiểm thử phải là một danh sách JSON ([...])."]

    if len(items) > MAX_SCENARIOS:
        warnings.append(f"Vượt giới hạn {MAX_SCENARIOS} kịch bản; chỉ chạy {MAX_SCENARIOS} kịch bản đầu.")
        items = items[:MAX_SCENARIOS]

    dyn_list = dynamic_classes or []
    valid_scenarios: list[dict[str, Any]] = []

    for idx, sc in enumerate(items):
        if not isinstance(sc, dict):
            warnings.append(f"Bỏ qua kịch bản #{idx + 1}: không phải object JSON.")
            continue
        name = str(sc.get("name", "")).strip()
        steps = sc.get("steps")
        if not re.match(r"^[a-zA-Z0-9_-]+$", name) or not isinstance(steps, list) or not steps:
            warnings.append(f"Bỏ qua kịch bản '{name or idx + 1}': tên hoặc steps không hợp lệ.")
            continue
        if len(steps) > MAX_STEPS_PER_SCENARIO:
            warnings.append(f"Bỏ qua kịch bản '{name}': vượt quá {MAX_STEPS_PER_SCENARIO} bước.")
            continue

        sc_ok = True
        for s_idx, step in enumerate(steps):
            if not isinstance(step, dict):
                warnings.append(f"Kịch bản '{name}' bước {s_idx + 1}: không phải object.")
                sc_ok = False
                break
            target = step.get("target", "")
            if not is_safe_contract_selector(str(target), static_ids, dyn_list):
                warnings.append(
                    f"Từ chối kịch bản '{name}' bước {s_idx + 1}: selector '{target}' ngoài hợp đồng hoặc chứa cú pháp không được phép."
                )
                sc_ok = False
                break

            if "do" in step:
                act = step.get("do")
                if act not in ALLOWED_ACTIONS:
                    warnings.append(f"Từ chối kịch bản '{name}' bước {s_idx + 1}: hành động '{act}' ngoài danh sách cho phép.")
                    sc_ok = False
                    break
                if act in ("fill", "press") and not isinstance(step.get("value"), str):
                    warnings.append(f"Từ chối kịch bản '{name}' bước {s_idx + 1}: thiếu chuỗi 'value'.")
                    sc_ok = False
                    break
            elif "expect" in step:
                exp = step.get("expect")
                if exp not in ALLOWED_EXPECTS:
                    warnings.append(f"Từ chối kịch bản '{name}' bước {s_idx + 1}: expect '{exp}' ngoài danh sách cho phép.")
                    sc_ok = False
                    break
                if exp == "count" and "equals" not in step and "at_least" not in step:
                    warnings.append(f"Từ chối kịch bản '{name}' bước {s_idx + 1}: expect='count' thiếu equals/at_least.")
                    sc_ok = False
                    break
                if exp in ("text_contains", "text_equals") and not isinstance(step.get("value"), str):
                    warnings.append(f"Từ chối kịch bản '{name}' bước {s_idx + 1}: expect='{exp}' thiếu 'value'.")
                    sc_ok = False
                    break
            else:
                warnings.append(f"Từ chối kịch bản '{name}' bước {s_idx + 1}: thiếu 'do' hoặc 'expect'.")
                sc_ok = False
                break

        if sc_ok:
            lint_msg = _check_dynamic_interaction_lint(name, steps, dyn_list)
            if lint_msg:
                warnings.append(lint_msg)
                continue
            weak_msg = _check_weak_text_contains_lint(name, steps)
            if weak_msg:
                warnings.append(weak_msg)
            arith_msg = _check_scenario_arithmetic_lint(name, steps, dyn_list)
            if arith_msg:
                warnings.append(arith_msg)
            valid_scenarios.append({"name": name, "steps": steps})

    return valid_scenarios, warnings


def parse_spec_criteria(spec_text: str, valid_scenario_names: set[str] | None = None) -> list[tuple[str, str, str | None]]:
    """Đọc '- [ ] <mô tả> {check: <mã>}' -> trả về (desc, normalized_code, invalid_reason)."""
    valid_sc = valid_scenario_names or set()
    criteria: list[tuple[str, str, str | None]] = []
    for raw_line in spec_text.splitlines():
        line = raw_line.strip()
        if not re.match(r"^-\s*\[\s*\]\s+", line):
            continue
        body = re.sub(r"^-\s*\[\s*\]\s+", "", line).strip()
        m = _CHECK_TAG_RE.search(body)
        invalid_reason: str | None = None
        if m:
            code = m.group(1).strip()
            desc = body[:m.start()].strip()
            if code.startswith("scenario:"):
                sc_name = code.split(":", 1)[1].strip()
                if sc_name not in valid_sc:
                    invalid_reason = f"Kịch bản '{sc_name}' không tồn tại hoặc đã bị từ chối"
                    code = "manual"
            elif code not in CHECK_CATALOG:
                invalid_reason = f"Mã kiểm tra '{code}' không có trong danh mục"
                code = "manual"
        else:
            code = "manual"
            desc = body
        if desc:
            criteria.append((desc, code, invalid_reason))
    return criteria


def validate_spec(spec_text: str) -> tuple[bool, list[str]]:
    """Kiểm tra spec.md bằng code ngay sau PM: hợp đồng tĩnh/động, kịch bản, selector, lint, mã check."""
    static_ids, dynamic_classes, contract_errors = parse_contract_elements(spec_text)
    scenarios, scenario_warnings = parse_scenarios(spec_text, static_ids, dynamic_classes)
    valid_sc_names = {s["name"] for s in scenarios}

    errors: list[str] = []
    errors.extend(contract_errors)
    errors.extend(scenario_warnings)

    for desc, _, invalid_reason in parse_spec_criteria(spec_text, valid_sc_names):
        if invalid_reason:
            errors.append(f"Tiêu chí '{desc}': {invalid_reason}")

    return len(errors) == 0, errors


_UNSAFE_SINK_RE = re.compile(
    r"\b(?:innerHTML|outerHTML)\s*(?:\+?=)|\b(?:insertAdjacentHTML|document\.write(?:ln)?)\s*\("
)
_EVAL_RE = re.compile(r"\b(?:eval\s*\(|new\s+Function\s*\()")
_CONST_ASSIGN_RE = re.compile(r"""\.(?:innerHTML|outerHTML)\s*=\s*(?:(['"])(?:\\.|(?!\1).)*\1|`[^`$]*`)\s*;?\s*$""")
_CONST_CALL_RE = re.compile(r"""(?:insertAdjacentHTML\s*\([^,]+,|document\.write(?:ln)?\s*\()\s*(?:(['"])(?:\\.|(?!\1).)*\1|`[^`$]*`)\s*\)\s*;?\s*$""")


def scan_unsafe_dom(js_code: str, filename: str = "script.js") -> tuple[list[str], list[str]]:
    """Quét mã JS phát hiện innerHTML/outerHTML/insertAdjacentHTML/document.write động và eval/new Function."""
    errors: list[str] = []
    warnings: list[str] = []
    for lineno, raw_line in enumerate(js_code.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("//"):
            continue
        if _EVAL_RE.search(line):
            errors.append(f"{filename}:{lineno}: Cấm dùng eval() hoặc new Function()")
            continue
        if _UNSAFE_SINK_RE.search(line):
            if "${" in line or "+" in line:
                errors.append(f"{filename}:{lineno}: Dùng DOM sink không an toàn với biến/nối chuỗi (nguy cơ XSS)")
            elif _CONST_ASSIGN_RE.search(line) or _CONST_CALL_RE.search(line):
                warnings.append(f"{filename}:{lineno}: Gán chuỗi hằng qua innerHTML/document.write (nên ưu tiên textContent)")
            else:
                errors.append(f"{filename}:{lineno}: Dùng innerHTML/outerHTML/insertAdjacentHTML/document.write với biểu thức động")
    return errors, warnings


def _check_js_balanced(js_text: str) -> bool:
    pairs = {"{": "}", "(": ")", "[": "]"}
    closing = set(pairs.values())
    stack: list[str] = []
    in_str: str | None = None
    in_line_comment = False
    in_block_comment = False
    escaped = False

    i = 0
    n = len(js_text)
    while i < n:
        ch = js_text[i]
        nxt = js_text[i + 1] if i + 1 < n else ""
        if in_line_comment:
            if ch == "\n":
                in_line_comment = False
            i += 1
            continue
        if in_block_comment:
            if ch == "*" and nxt == "/":
                in_block_comment = False
                i += 2
                continue
            i += 1
            continue
        if in_str:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == in_str:
                in_str = None
            i += 1
            continue
        if ch == "/" and nxt == "/":
            in_line_comment = True
            i += 2
            continue
        if ch == "/" and nxt == "*":
            in_block_comment = True
            i += 2
            continue
        if ch in ('"', "'", "`"):
            in_str = ch
            i += 1
            continue
        if ch in pairs:
            stack.append(pairs[ch])
        elif ch in closing:
            if not stack or stack[-1] != ch:
                return False
            stack.pop()
        i += 1
    return in_str is None and not in_block_comment and len(stack) == 0


def _run_single_scenario(page: Any, index_uri: str, scenario: dict[str, Any]) -> dict[str, Any]:
    name = scenario["name"]
    steps = scenario["steps"]
    page.goto(index_uri, wait_until="load")
    page.wait_for_timeout(150)

    for idx, step in enumerate(steps, start=1):
        target = step["target"].strip()
        try:
            if "do" in step:
                act = step["do"]
                loc = page.locator(target).first
                if act == "fill":
                    loc.fill(step["value"], timeout=STEP_TIMEOUT_MS)
                elif act == "click":
                    loc.click(timeout=STEP_TIMEOUT_MS)
                elif act == "press":
                    loc.press(step["value"], timeout=STEP_TIMEOUT_MS)
            else:
                exp = step["expect"]
                if exp == "count":
                    actual_cnt = page.locator(target).count()
                    if "equals" in step and actual_cnt != int(step["equals"]):
                        return {
                            "name": name,
                            "passed": False,
                            "failed_step": idx,
                            "expected": f"count({target}) == {step['equals']}",
                            "actual": f"{actual_cnt}",
                        }
                    if "at_least" in step and actual_cnt < int(step["at_least"]):
                        return {
                            "name": name,
                            "passed": False,
                            "failed_step": idx,
                            "expected": f"count({target}) >= {step['at_least']}",
                            "actual": f"{actual_cnt}",
                        }
                elif exp == "text_contains":
                    actual_txt = page.locator(target).first.inner_text(timeout=STEP_TIMEOUT_MS)
                    if step["value"] not in actual_txt:
                        return {
                            "name": name,
                            "passed": False,
                            "failed_step": idx,
                            "expected": f"text_contains '{step['value']}'",
                            "actual": f"'{actual_txt.strip()}'",
                        }
                elif exp == "text_equals":
                    actual_txt = page.locator(target).first.inner_text(timeout=STEP_TIMEOUT_MS).strip()
                    if actual_txt != step["value"].strip():
                        return {
                            "name": name,
                            "passed": False,
                            "failed_step": idx,
                            "expected": f"text_equals '{step['value']}'",
                            "actual": f"'{actual_txt}'",
                        }
                elif exp == "visible":
                    page.locator(target).first.wait_for(state="visible", timeout=STEP_TIMEOUT_MS)
                elif exp == "hidden":
                    page.locator(target).first.wait_for(state="hidden", timeout=STEP_TIMEOUT_MS)
        except Exception as exc:
            short_err = mask_secrets(str(exc)).splitlines()[0][:120]
            return {
                "name": name,
                "passed": False,
                "failed_step": idx,
                "expected": f"{step}",
                "actual": f"Lỗi: {short_err}",
            }

    return {
        "name": name,
        "passed": True,
        "failed_step": None,
        "expected": f"Đạt {len(steps)}/{len(steps)} bước",
        "actual": "OK",
    }


def _run_playwright_measurements(
    project_dir: Path,
    scenarios: list[dict[str, Any]] | None = None,
    timeout_seconds: int = 20,
) -> tuple[dict[str, Any], str | None]:
    metrics: dict[str, Any] = {
        "ran": False,
        "note": "",
        "scroll_320": None,
        "scroll_1280": None,
        "img_loaded": 0,
        "svg_visible": 0,
        "duplicate_ids": [],
        "console_errors": [],
        "failed_requests": [],
        "contrast_issues": [],
        "contrast_min_ratio": None,
        "scenario_results": [],
    }
    if not TESTER_USE_BROWSER:
        metrics["note"] = "Đã tắt (TESTER_USE_BROWSER=false)"
        return metrics, None

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        metrics["note"] = "Chưa cài Playwright"
        return metrics, None

    index_path = resolve_safe_path(project_dir, "index.html")
    screenshot_target = resolve_safe_path(project_dir, "screenshot.png")
    screenshot_mobile_target = resolve_safe_path(project_dir, "screenshot-mobile.png")
    browser = None
    try:
        with sync_playwright() as p:
            try:
                browser = p.chromium.launch(headless=True)
            except Exception as exc:
                metrics["note"] = f"Không khởi động được Chromium ({mask_secrets(str(exc)).splitlines()[0][:80]})"
                return metrics, None

            metrics["ran"] = True
            page = browser.new_page(viewport={"width": 1280, "height": 720})
            page.set_default_timeout(timeout_seconds * 1000)

            console_errors: list[str] = []
            failed_requests: list[str] = []
            page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
            page.on("pageerror", lambda err: console_errors.append(str(err)))
            page.on("requestfailed", lambda req: failed_requests.append(f"{req.url} ({req.failure})"))

            index_uri = index_path.as_uri()
            page.goto(index_uri, wait_until="load")
            page.wait_for_timeout(300)

            metrics["scroll_1280"] = bool(page.evaluate("document.documentElement.scrollWidth > window.innerWidth"))
            illu = page.evaluate(
                """(() => {
                    const imgs = Array.from(document.querySelectorAll('img'));
                    const loaded = imgs.filter(i => i.complete && i.naturalWidth > 0).length;
                    const svgs = Array.from(document.querySelectorAll('svg'));
                    const svgVisible = svgs.filter(s => {
                        const r = s.getBoundingClientRect();
                        return r.width > 0 && r.height > 0;
                    }).length;
                    return { loaded, svgVisible };
                })()"""
            )
            metrics["img_loaded"] = int(illu["loaded"])
            metrics["svg_visible"] = int(illu["svgVisible"])

            page.set_viewport_size({"width": 320, "height": 640})
            page.wait_for_timeout(150)
            metrics["scroll_320"] = bool(page.evaluate("document.documentElement.scrollWidth > window.innerWidth"))

            # Đo tương phản ở 1280px và 375px (chế độ sáng & tối)
            contrast_js = """(() => {
                function parseRgba(s) {
                    if (!s || s === 'transparent') return [0, 0, 0, 0];
                    const m = s.match(/rgba?\\((\\d+),\\s*(\\d+),\\s*(\\d+)(?:,\\s*([\\d.]+))?\\)/);
                    if (!m) return [0, 0, 0, 0];
                    return [+m[1], +m[2], +m[3], m[4] === undefined ? 1 : +m[4]];
                }
                function blend(fg, bg) {
                    const a = fg[3];
                    return [
                        Math.round(fg[0] * a + bg[0] * (1 - a)),
                        Math.round(fg[1] * a + bg[1] * (1 - a)),
                        Math.round(fg[2] * a + bg[2] * (1 - a)),
                        1
                    ];
                }
                function effectiveBg(el, fallbackRgb) {
                    const chain = [];
                    let cur = el;
                    while (cur && cur.nodeType === 1) {
                        chain.push(parseRgba(getComputedStyle(cur).backgroundColor));
                        cur = cur.parentElement;
                    }
                    let acc = [fallbackRgb[0], fallbackRgb[1], fallbackRgb[2], 1];
                    for (let i = chain.length - 1; i >= 0; i--) {
                        if (chain[i][3] > 0) acc = blend(chain[i], acc);
                    }
                    return acc.slice(0, 3);
                }
                function lum(rgb) {
                    const c = rgb.map(v => {
                        const x = v / 255;
                        return x <= 0.03928 ? x / 12.92 : Math.pow((x + 0.055) / 1.055, 2.4);
                    });
                    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
                }
                function ratio(fg, bg) {
                    const l1 = lum(fg), l2 = lum(bg);
                    return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
                }
                function hasDirectText(el) {
                    for (const n of el.childNodes) {
                        if (n.nodeType === 3 && n.nodeValue && n.nodeValue.trim().length > 0) return true;
                    }
                    return false;
                }
                const isDarkMedia = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
                const csRoot = getComputedStyle(document.documentElement);
                const usesDarkCanvas = isDarkMedia && (csRoot.colorScheme || '').includes('dark');
                const fallback = usesDarkCanvas ? [17, 24, 39] : [255, 255, 255];
                const issues = [];
                let minRatio = 99;
                const seen = new Set();
                const targets = document.querySelectorAll('h1, h2, h3, p, label, li, span, a[href], button, [role="button"], input[type="submit"]');
                for (const el of targets) {
                    if (seen.size >= 40) break;
                    const rect = el.getBoundingClientRect();
                    if (rect.width <= 0 || rect.height <= 0) continue;
                    const isCtrl = el.matches('a[href], button, [role="button"], input[type="submit"]');
                    if (!isCtrl && !hasDirectText(el)) continue;
                    const cs = getComputedStyle(el);
                    if (cs.visibility === 'hidden' || cs.display === 'none' || parseFloat(cs.opacity) === 0) continue;
                    const fg = parseRgba(cs.color).slice(0, 3);
                    const bg = effectiveBg(el, fallback);
                    const r = ratio(fg, bg);
                    if (r < minRatio) minRatio = r;
                    const fs = parseFloat(cs.fontSize) || 16;
                    const fw = parseInt(cs.fontWeight, 10) || 400;
                    const isLarge = fs >= 24 || (fs >= 18.66 && fw >= 700);
                    const req = isLarge ? 3.0 : 4.5;
                    if (r < req) {
                        const tag = el.tagName.toLowerCase() + (el.id ? '#' + el.id : '');
                        if (!seen.has(tag)) {
                            seen.add(tag);
                            issues.push({tag, ratio: +r.toFixed(2), req, fg: cs.color, bg: `rgb(${bg.join(',')})`});
                        }
                    }
                }
                return { minRatio: minRatio === 99 ? null : +minRatio.toFixed(2), issues };
            })()"""

            contrast_issues: list[str] = []
            contrast_min: float | None = None
            page.add_style_tag(content="*, *::before, *::after { transition: none !important; animation: none !important; }")
            for vp_w, vp_h in ((1280, 720), (375, 812)):
                page.set_viewport_size({"width": vp_w, "height": vp_h})
                for scheme in ("light", "dark"):
                    page.emulate_media(color_scheme=scheme)
                    page.wait_for_timeout(250)
                    cres = page.evaluate(contrast_js)
                    mr = cres.get("minRatio")
                    if mr is not None:
                        contrast_min = mr if contrast_min is None else min(contrast_min, mr)
                    for iss in (cres.get("issues") or [])[:3]:
                        contrast_issues.append(
                            f"{vp_w}px/{scheme} {iss['tag']}={iss['ratio']}<{iss['req']} ({iss['fg']} tren {iss['bg']})"
                        )
            page.emulate_media(color_scheme="light")
            metrics["contrast_issues"] = contrast_issues[:6]
            metrics["contrast_min_ratio"] = contrast_min

            # Chạy kịch bản & kiểm tra trùng lặp id trên DOM thật sau khi tạo phần tử động
            page.set_viewport_size({"width": 1280, "height": 720})
            sc_start = time.perf_counter()
            sc_results: list[dict[str, Any]] = []
            dup_ids_all: set[str] = set()
            for sc in (scenarios or []):
                if time.perf_counter() - sc_start > SCENARIOS_TOTAL_TIMEOUT_S:
                    sc_results.append({
                        "name": sc["name"],
                        "passed": False,
                        "failed_step": 0,
                        "expected": f"Hoàn thành trong {SCENARIOS_TOTAL_TIMEOUT_S}s",
                        "actual": "Vượt quá tổng thời gian 25s",
                    })
                    continue
                sc_results.append(_run_single_scenario(page, index_uri, sc))
                dups = page.evaluate(
                    """(() => {
                        const counts = {};
                        for (const el of document.querySelectorAll('[id]')) {
                            counts[el.id] = (counts[el.id] || 0) + 1;
                        }
                        return Object.keys(counts).filter(k => counts[k] > 1);
                    })()"""
                )
                dup_ids_all.update(dups or [])

            if not scenarios:
                dups = page.evaluate(
                    """(() => {
                        const counts = {};
                        for (const el of document.querySelectorAll('[id]')) {
                            counts[el.id] = (counts[el.id] || 0) + 1;
                        }
                        return Object.keys(counts).filter(k => counts[k] > 1);
                    })()"""
                )
                dup_ids_all.update(dups or [])

            metrics["duplicate_ids"] = sorted(dup_ids_all)
            metrics["scenario_results"] = sc_results
            metrics["console_errors"] = console_errors[:5]
            metrics["failed_requests"] = failed_requests[:5]

            # Chụp ảnh màn hình 1280px và 375px sau khi chạy kịch bản (blur để tránh viền focus giả)
            page.set_viewport_size({"width": 1280, "height": 720})
            page.evaluate("if (document.activeElement) document.activeElement.blur();")
            page.wait_for_timeout(150)
            page.screenshot(path=str(screenshot_target), full_page=True)

            page.set_viewport_size({"width": 375, "height": 812})
            page.evaluate("if (document.activeElement) document.activeElement.blur();")
            page.wait_for_timeout(150)
            page.screenshot(path=str(screenshot_mobile_target), full_page=True)
    except Exception as exc:
        metrics["note"] = f"Lỗi Playwright: {mask_secrets(str(exc)).splitlines()[0][:80]}"
        return metrics, None
    finally:
        if browser is not None:
            try:
                browser.close()
            except Exception:
                pass

    shot = str(screenshot_target) if screenshot_target.exists() else None
    return metrics, shot


def run_all_checks(
    project_dir: Path,
    spec_text: str = "",
    playwright_fn: Callable[[Path, list[dict[str, Any]]], tuple[dict[str, Any], str | None]] | None = None,
) -> tuple[dict[str, CheckResult], str | None, list[dict[str, Any]], list[str]]:
    """Chạy tất cả phép đo cố định + hợp đồng phần tử tĩnh + kịch bản hành vi."""
    results: dict[str, CheckResult] = {}

    try:
        html_text = safe_read_file(project_dir, "index.html")
    except FileNotFoundError:
        html_text = ""

    soup = BeautifulSoup(html_text, "html.parser") if html_text.strip() else None
    html_check_raw = check_html_file(project_dir, "index.html") if html_text.strip() else "[LOI HTML]\n- File index.html rỗng hoặc không tồn tại."
    html_err_lines = [ln[2:].strip() for ln in html_check_raw.splitlines() if ln.startswith("- ") and not ln.startswith("- [Canh bao nhe]")]

    # 1. html_valid
    has_html_body = bool(soup and soup.find("html") and soup.find("body"))
    results["html_valid"] = CheckResult(
        code="html_valid",
        passed=bool(html_text.strip()) and has_html_body,
        value=f"{len(html_text)} ký tự, thẻ html/body: {'Có' if has_html_body else 'Thiếu'}",
    )

    # 2. contract_ids_present (CHỈ kiểm tra phần tử tĩnh)
    static_ids, dynamic_classes, contract_errors = parse_contract_elements(spec_text)
    if not static_ids:
        results["contract_ids_present"] = CheckResult(
            code="contract_ids_present",
            passed=None,
            value="Không có phần tử tĩnh trong hợp đồng",
        )
    else:
        missing_ids = [cid for cid in static_ids if not (soup and soup.find(id=cid))]
        if missing_ids:
            results["contract_ids_present"] = CheckResult(
                code="contract_ids_present",
                passed=False,
                value=f"Thiếu id: {', '.join('#' + m for m in missing_ids)}",
            )
        else:
            results["contract_ids_present"] = CheckResult(
                code="contract_ids_present",
                passed=True,
                value=f"Đủ {len(static_ids)} id tĩnh ({', '.join('#' + c for c in static_ids)})",
            )

    # 3. no_external_resources
    ext_errs = [e for e in html_err_lines if "Tai nguyen ngoai" in e]
    results["no_external_resources"] = CheckResult(
        code="no_external_resources",
        passed=len(ext_errs) == 0,
        value="Không có" if not ext_errs else "; ".join(ext_errs[:3]),
    )

    # 4. links_work_local
    local_errs = [e for e in html_err_lines if "Thieu tai nguyen cuc bo" in e or "Lien ket tai nguyen khong hop le" in e]
    results["links_work_local"] = CheckResult(
        code="links_work_local",
        passed=len(local_errs) == 0,
        value="Đủ tài nguyên cục bộ" if not local_errs else "; ".join(local_errs[:3]),
    )

    # 5. has_link
    links = soup.find_all("a") if soup else []
    hrefs = [str(a.get("href", "")).strip() for a in links if str(a.get("href", "")).strip()]
    results["has_link"] = CheckResult(
        code="has_link",
        passed=len(hrefs) > 0,
        value=f"{len(hrefs)} liên kết ({', '.join(hrefs[:3])})" if hrefs else "0 liên kết",
    )

    # 6. css_balanced
    css_issues: list[str] = []
    css_checked: list[str] = []
    for css_name in ("design.css", "style.css"):
        try:
            css_text = safe_read_file(project_dir, css_name).strip()
            css_checked.append(css_name)
            if not css_text:
                css_issues.append(f"{css_name} rỗng")
            elif not check_css_balanced(css_text):
                css_issues.append(f"{css_name} lệch ngoặc {{}}")
        except FileNotFoundError:
            pass
    results["css_balanced"] = CheckResult(
        code="css_balanced",
        passed=len(css_issues) == 0,
        value=", ".join(css_checked) + " hợp lệ" if not css_issues and css_checked else (", ".join(css_issues) if css_issues else "Không có file CSS"),
    )

    # 7. js_syntax_ok
    try:
        js_text = safe_read_file(project_dir, "script.js")
        if not js_text.strip():
            results["js_syntax_ok"] = CheckResult(code="js_syntax_ok", passed=False, value="script.js bị rỗng")
        elif not _check_js_balanced(js_text):
            results["js_syntax_ok"] = CheckResult(code="js_syntax_ok", passed=False, value="script.js lệch ngoặc/chuỗi")
        else:
            node_bin = shutil.which("node")
            if node_bin:
                proc = subprocess.run(
                    [node_bin, "--check", "script.js"],
                    cwd=str(project_dir.resolve()),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=10,
                    shell=False,
                )
                if proc.returncode == 0:
                    results["js_syntax_ok"] = CheckResult(code="js_syntax_ok", passed=True, value="node --check OK")
                else:
                    results["js_syntax_ok"] = CheckResult(code="js_syntax_ok", passed=False, value=proc.stderr.strip()[:150])
            else:
                results["js_syntax_ok"] = CheckResult(code="js_syntax_ok", passed=True, value="Cân bằng ngoặc OK (không có Node.js)")
    except FileNotFoundError:
        results["js_syntax_ok"] = CheckResult(code="js_syntax_ok", passed=None, value="Không có script.js")

    # 7b. no_unsafe_dom (quét cả script.js và <script> nội tuyến trong index.html)
    dom_errors: list[str] = []
    dom_warnings: list[str] = []
    has_any_js = False
    try:
        js_for_dom = safe_read_file(project_dir, "script.js")
        if js_for_dom.strip():
            has_any_js = True
            e_js, w_js = scan_unsafe_dom(js_for_dom, "script.js")
            dom_errors.extend(e_js)
            dom_warnings.extend(w_js)
    except FileNotFoundError:
        pass

    if soup:
        for idx_sc, sc_tag in enumerate(soup.find_all("script"), start=1):
            if sc_tag.get("src"):
                continue
            inline_js = sc_tag.string or sc_tag.get_text() or ""
            if inline_js.strip():
                has_any_js = True
                e_in, w_in = scan_unsafe_dom(inline_js, f"index.html<script#{idx_sc}>")
                dom_errors.extend(e_in)
                dom_warnings.extend(w_in)

    if not has_any_js:
        results["no_unsafe_dom"] = CheckResult(code="no_unsafe_dom", passed=None, value="Không có JS")
    elif dom_errors:
        results["no_unsafe_dom"] = CheckResult(
            code="no_unsafe_dom",
            passed=False,
            value="; ".join(dom_errors[:3]),
        )
    else:
        val_ok = "An toàn (dùng DOM/textContent)"
        if dom_warnings:
            val_ok += f" [Cảnh báo: {dom_warnings[0]}]"
        results["no_unsafe_dom"] = CheckResult(code="no_unsafe_dom", passed=True, value=val_ok)

    # 8. Scenarios + Playwright + no_duplicate_ids
    scenarios, scenario_warnings = parse_scenarios(spec_text, static_ids, dynamic_classes)
    all_warnings = contract_errors + scenario_warnings

    pw_runner = playwright_fn or _run_playwright_measurements
    pw, shot = pw_runner(project_dir, scenarios) if html_text.strip() else ({"ran": False, "note": "Không có index.html"}, None)

    imgs = soup.find_all("img") if soup else []
    svgs = soup.find_all("svg") if soup else []

    # Kiểm tra trùng lặp id trên HTML tĩnh trước
    static_id_counts: dict[str, int] = {}
    if soup:
        for el in soup.find_all(attrs={"id": True}):
            eid = str(el.get("id", "")).strip()
            if eid:
                static_id_counts[eid] = static_id_counts.get(eid, 0) + 1
    static_dups = [k for k, v in static_id_counts.items() if v > 1]

    if pw.get("ran"):
        img_loaded = int(pw.get("img_loaded", 0))
        svg_visible = int(pw.get("svg_visible", 0))
        broken_img = len(imgs) > 0 and img_loaded < len(imgs)
        illu_ok = (not broken_img) and (img_loaded > 0 or svg_visible > 0)
        results["has_illustration"] = CheckResult(
            code="has_illustration",
            passed=illu_ok,
            value=f"img={len(imgs)} (naturalWidth>0: {img_loaded}), svg={len(svgs)} (hiển thị>0px: {svg_visible})",
        )
        c_errs = pw.get("console_errors", [])
        f_reqs = pw.get("failed_requests", [])
        s320 = bool(pw.get("scroll_320"))
        s1280 = bool(pw.get("scroll_1280"))
        dom_dups = sorted(set(static_dups) | set(pw.get("duplicate_ids", [])))
        results["no_duplicate_ids"] = CheckResult(
            code="no_duplicate_ids",
            passed=len(dom_dups) == 0,
            value="Không có id trùng" if not dom_dups else f"Trùng id: {', '.join('#' + d for d in dom_dups)}",
        )
        results["no_console_errors"] = CheckResult(
            code="no_console_errors",
            passed=len(c_errs) == 0,
            value="0 lỗi" if not c_errs else "; ".join(c_errs[:2]),
        )
        results["no_failed_requests"] = CheckResult(
            code="no_failed_requests",
            passed=len(f_reqs) == 0,
            value="0 request lỗi" if not f_reqs else "; ".join(f_reqs[:2]),
        )
        results["no_hscroll_320"] = CheckResult(
            code="no_hscroll_320",
            passed=not s320,
            value="Không cuộn ngang" if not s320 else "Có cuộn ngang (LỖI)",
        )
        results["no_hscroll_1280"] = CheckResult(
            code="no_hscroll_1280",
            passed=not s1280,
            value="Không cuộn ngang" if not s1280 else "Có cuộn ngang (LỖI)",
        )
        c_issues = pw.get("contrast_issues") or []
        c_min = pw.get("contrast_min_ratio")
        if c_issues:
            results["contrast_ok"] = CheckResult(
                code="contrast_ok",
                passed=False,
                value="; ".join(c_issues[:3]),
            )
        elif c_min is None:
            results["contrast_ok"] = CheckResult(
                code="contrast_ok",
                passed=True,
                value="Đạt (không có phần tử cần đo)",
            )
        else:
            results["contrast_ok"] = CheckResult(
                code="contrast_ok",
                passed=True,
                value=f"Đạt (tỷ lệ thấp nhất: {c_min:.2f})",
            )
    else:
        note = pw.get("note", "Chưa chạy trình duyệt")
        results["has_illustration"] = CheckResult(
            code="has_illustration",
            passed=(len(imgs) > 0 or len(svgs) > 0),
            value=f"img={len(imgs)}, svg={len(svgs)} ({note})",
        )
        results["no_duplicate_ids"] = CheckResult(
            code="no_duplicate_ids",
            passed=len(static_dups) == 0,
            value="Không có id trùng (HTML tĩnh)" if not static_dups else f"Trùng id: {', '.join('#' + d for d in static_dups)}",
        )
        for code in ("no_console_errors", "no_failed_requests", "no_hscroll_320", "no_hscroll_1280", "contrast_ok"):
            results[code] = CheckResult(code=code, passed=None, value=note)

    sc_results: list[dict[str, Any]] = pw.get("scenario_results", [])
    for sc_res in sc_results:
        sc_code = f"scenario:{sc_res['name']}"
        if sc_res["passed"]:
            results[sc_code] = CheckResult(code=sc_code, passed=True, value=sc_res["expected"])
        else:
            results[sc_code] = CheckResult(
                code=sc_code,
                passed=False,
                value=f"Lỗi bước {sc_res['failed_step']}: mong đợi {sc_res['expected']}, thực tế {sc_res['actual']}",
            )

    results["manual"] = CheckResult(code="manual", passed=None, value="Cần người xem thủ công")
    return results, shot, sc_results, all_warnings


def evaluate_spec_criteria(
    spec_text: str,
    results: dict[str, CheckResult],
    valid_scenario_names: set[str] | None = None,
) -> list[dict[str, Any]]:
    if valid_scenario_names is None:
        valid_scenario_names = {
            k.split(":", 1)[1] for k in results if k.startswith("scenario:")
        }
    evaluated: list[dict[str, Any]] = []
    for desc, code, _ in parse_spec_criteria(spec_text, valid_scenario_names):
        chk = results.get(code, results["manual"])
        if code == "manual" or chk.passed is None:
            status = "CẦN XEM TAY"
        elif chk.passed:
            status = "PASS"
        else:
            status = "FAIL"
        evaluated.append({
            "description": desc,
            "code": code,
            "status": status,
            "value": chk.value,
        })
    return evaluated


def _sanitize_llm_notes(llm_notes: str) -> str:
    kept: list[str] = []
    skip_section = False
    for raw in llm_notes.splitlines():
        s = raw.strip()
        low = s.lower()
        if low.startswith(("# báo cáo", "# bao cao")):
            continue
        if low.startswith((
            "## kết luận", "## ket luan",
            "## kiểm tra bắt buộc", "## kiem tra bat buoc",
            "## tiêu chí nghiệm thu", "## tieu chi nghiem thu",
            "## kết quả kịch bản", "## ket qua kich ban",
        )):
            skip_section = True
            continue
        if low.startswith("## "):
            skip_section = False
            continue
        if skip_section and re.match(r"^-\s*\[.*?(pass|fail).*?\]", low):
            continue
        skip_section = False
        kept.append(raw)
    return "\n".join(kept).strip()


def build_code_tester_notes(
    results: dict[str, CheckResult],
    failed_errors: list[str],
    scenario_results: list[dict[str, Any]] | None = None,
) -> str:
    """Sinh nhận xét & gợi ý sửa lỗi hoàn toàn bằng code từ bằng chứng đo được (0 LLM)."""
    if not failed_errors:
        return "Không phát hiện lỗi."

    lines: list[str] = []
    for code in MANDATORY_CHECKS:
        chk = results.get(code)
        if chk and chk.passed is False:
            lines.append(f"- **[{code}]** {chk.value} — Kiểm tra và sửa trực tiếp trong `index.html` / `style.css` / `script.js`.")

    for sc in (scenario_results or []):
        if not sc.get("passed"):
            lines.append(
                f"- **[scenario:{sc['name']}]** Thất bại ở bước {sc['failed_step']}: "
                f"mong đợi `{sc['expected']}`, thực tế `{sc['actual']}`. "
                "Kiểm tra lại logic xử lý sự kiện/DOM trong `script.js` và phần tử tương ứng trong `index.html`."
            )

    return "\n".join(lines) if lines else "Cần sửa các mục FAIL ở trên."


def build_test_report(
    spec_text: str,
    results: dict[str, CheckResult],
    llm_notes: str = "",
    scenario_results: list[dict[str, Any]] | None = None,
    scenario_warnings: list[str] | None = None,
) -> tuple[str, str, list[dict[str, Any]], list[str]]:
    evaluated = evaluate_spec_criteria(spec_text, results)

    failed_errors: list[str] = []
    mandatory_rows: list[str] = ["| Mã kiểm tra | Kết quả | Giá trị đo được |", "| --- | --- | --- |"]
    for code in MANDATORY_CHECKS:
        chk = results[code]
        if chk.passed is None:
            st_label = "BỎ QUA"
        elif chk.passed:
            st_label = "PASS"
        else:
            st_label = "FAIL"
            failed_errors.append(f"[{code}] {chk.value}")
        mandatory_rows.append(f"| `{code}` | {st_label} | {chk.value} |")

    sc_lines: list[str] = []
    for sc in (scenario_results or []):
        if not sc["passed"]:
            err_msg = f"[scenario:{sc['name']}] Bước {sc['failed_step']}: mong đợi {sc['expected']}, thực tế {sc['actual']}"
            failed_errors.append(err_msg)
            sc_lines.append(f"- **[FAIL]** `{sc['name']}` — Bước {sc['failed_step']}: mong đợi `{sc['expected']}`, thực tế `{sc['actual']}`")
        else:
            sc_lines.append(f"- **[PASS]** `{sc['name']}` — {sc['expected']}")
    for w in (scenario_warnings or []):
        sc_lines.append(f"- **[CẢNH BÁO KỊCH BẢN]** {w}")

    criteria_lines: list[str] = []
    for item in evaluated:
        if item["status"] == "FAIL":
            err_entry = f"[{item['code']}] {item['description']}: {item['value']}"
            if not any(e.startswith(f"[{item['code']}]") for e in failed_errors):
                failed_errors.append(err_entry)
        criteria_lines.append(
            f"- **[{item['status']}]** {item['description']} *(Mã `{item['code']}`: {item['value']})*"
        )

    if not criteria_lines:
        criteria_lines.append("- **[CẦN XEM TAY]** Không tìm thấy mục `- [ ]` trong `spec.md`.")

    verdict = "FAIL" if failed_errors else "PASS"
    cleaned_notes = _sanitize_llm_notes(llm_notes) if llm_notes.strip() else ""
    notes_clean = cleaned_notes or build_code_tester_notes(results, failed_errors, scenario_results)

    sc_section = ""
    if sc_lines:
        sc_section = "\n\n## Kết quả kịch bản kiểm thử\n" + "\n".join(sc_lines)

    report_md = (
        f"# Báo cáo kiểm thử (Test Report)\n\n"
        f"## Kết luận: {verdict}\n\n"
        f"## Kiểm tra bắt buộc\n"
        + "\n".join(mandatory_rows)
        + sc_section
        + "\n\n## Tiêu chí nghiệm thu\n"
        + "\n".join(criteria_lines)
        + "\n\n## Nhận xét & Gợi ý sửa lỗi\n"
        + notes_clean
        + "\n"
    )
    return report_md, verdict, evaluated, failed_errors
