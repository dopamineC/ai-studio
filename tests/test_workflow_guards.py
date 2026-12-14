"""Unit tests KHONG goi API that cho Giai doan 2: parse blocks, whitelist, fix loop, budget, Playwright fallback."""

from __future__ import annotations

import builtins
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

import config
import workflow
from checks import (
    CHECK_CATALOG,
    MANDATORY_CHECKS,
    CheckResult,
    _run_playwright_measurements,
    build_test_report,
    evaluate_spec_criteria,
    is_safe_contract_selector,
    parse_contract_elements,
    parse_contract_ids,
    parse_scenarios,
    parse_spec_criteria,
    run_all_checks,
    validate_spec,
)
from config import LLMExecutionError, classify_llm_error, get_api_key_for_model, get_model_for_agent
from workflow import (
    _check_js_not_truncated,
    _execute_with_fallback,
    _run_with_timeout,
    _verify_dev_output,
    parse_file_blocks,
    run_studio,
)


def test_parse_file_blocks_whitelist_multi_and_screenshot_blocked() -> None:
    raw = """
=== FILE: index.html ===
<!DOCTYPE html><html><body><h1>OK</h1></body></html>
=== END FILE ===

=== FILE: design.css ===
:root { --bg: #fff; }
=== END FILE ===

=== FILE: style.css ===
body { background: var(--bg); }
=== END FILE ===

=== FILE: screenshot.png ===
not allowed from LLM
=== END FILE ===

=== FILE: ../evil.txt ===
hack
=== END FILE ===

=== FILE: script.js ===
console.log("truncated"
"""
    accepted, warnings, unclosed = parse_file_blocks(raw)
    assert set(accepted.keys()) == {"index.html", "design.css", "style.css"}
    assert len(warnings) == 2  # screenshot.png + ../evil.txt bi tu choi
    assert unclosed == ["script.js"]


def test_error_classification_gemini_and_groq() -> None:
    gemini_daily = classify_llm_error(
        RuntimeError("429 - Generate content requests per day limit exceeded on Free Tier"),
        model_name="gemini/gemini-3.8-flash",
    )
    assert gemini_daily.retryable is False
    assert gemini_daily.is_daily_quota is True

    groq_daily = classify_llm_error(
        RuntimeError("Rate limit reached for tokens per day (TPD)"),
        model_name="groq/openai/gpt-oss-120b",
    )
    assert groq_daily.retryable is False
    assert groq_daily.is_daily_quota is True

    per_min = classify_llm_error(
        RuntimeError("429 Too Many Requests. Retry-After: 120"),
        model_name="groq/openai/gpt-oss-20b",
    )
    assert per_min.retryable is True
    assert per_min.retry_after == 60.0

    assert classify_llm_error(RuntimeError("503 Service Unavailable")).retryable is True
    assert classify_llm_error(RuntimeError("401 Invalid API key")).retryable is False


def test_per_agent_model_and_provider_key_selection(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "LLM_MODEL", "gemini/gemini-3.8-flash")
    monkeypatch.setenv("LLM_MODEL_DEV", "groq/openai/gpt-oss-120b")
    monkeypatch.delenv("LLM_MODEL_PM", raising=False)

    monkeypatch.setenv("GEMINI_API_KEY", "gem_key_123")
    monkeypatch.setenv("GROQ_API_KEY", "groq_key_456")
    monkeypatch.setenv("OPENROUTER_API_KEY", "or_key_789")

    assert get_model_for_agent("dev") == "groq/openai/gpt-oss-120b"
    assert get_model_for_agent("pm") == "gemini/gemini-3.8-flash"
    assert get_api_key_for_model("gemini/gemini-3.8-flash") == "gem_key_123"
    assert get_api_key_for_model("groq/openai/gpt-oss-120b") == "groq_key_456"
    assert get_api_key_for_model("openrouter/meta-llama/llama-3.3-8b-instruct:free") == "or_key_789"


def test_fallback_on_daily_quota(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_MODEL_PM", "gemini/gemini-3.8-flash")
    monkeypatch.setattr(workflow, "LLM_FALLBACK_MODEL", "groq/qwen/qwen3.8-27b")

    logs: list[str] = []

    def fake_factory(project_dir: Path, model_name: str | None = None) -> SimpleNamespace:
        return SimpleNamespace(llm=SimpleNamespace(model=model_name))

    def fake_runner(agent: SimpleNamespace) -> str:
        if agent.llm.model == "gemini/gemini-3.8-flash":
            raise LLMExecutionError("Het quota NGAY", is_daily_quota=True, model_name=agent.llm.model)
        return "# Spec OK"

    out, counts = _execute_with_fallback(
        fake_factory,  # type: ignore[arg-type]
        tmp_path,
        "pm",
        "PM",
        fake_runner,
        lambda a, m: logs.append(f"{a}: {m}"),
    )
    assert out == "# Spec OK"
    assert counts == {"groq/qwen/qwen3.8-27b": 1}
    assert any("Fallback" in msg for msg in logs)


def test_missing_playwright_graceful_fallback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "index.html").write_text("<html><body><h1>Hi</h1></body></html>", encoding="utf-8")
    monkeypatch.setattr("checks.TESTER_USE_BROWSER", True)

    orig_import = builtins.__import__

    def fake_import(name: str, *args: object, **kwargs: object) -> object:
        if name.startswith("playwright"):
            raise ImportError("No module named 'playwright'")
        return orig_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    metrics, shot = _run_playwright_measurements(tmp_path)
    assert metrics["ran"] is False
    assert "Chưa cài Playwright" in metrics["note"]
    assert shot is None


_TODO_SPEC = """# Đặc tả: Todo List

## Mục tiêu
- Quản lý công việc

## Tính năng
- Thêm, xóa, đếm việc

## Yêu cầu giao diện
- Gọn

## Giao diện bắt buộc
### Phần tử tĩnh
- `#todo-input`: Ô nhập
- `#add-btn`: Nút thêm
- `#todo-list`: Danh sách việc
- `#todo-count`: Số việc còn lại

### Phần tử động
- `.todo-delete`: Nút xóa từng việc, nằm trong `#todo-list li`

## Kịch bản kiểm thử
```json
[
  {
    "name": "them_viec",
    "steps": [
      {"do": "fill", "target": "#todo-input", "value": "Mua sữa"},
      {"do": "click", "target": "#add-btn"},
      {"expect": "count", "target": "#todo-list li", "equals": 1},
      {"expect": "text_equals", "target": "#todo-count", "value": "1"}
    ]
  },
  {
    "name": "xoa_viec",
    "steps": [
      {"do": "fill", "target": "#todo-input", "value": "Học bài"},
      {"do": "click", "target": "#add-btn"},
      {"do": "fill", "target": "#todo-input", "value": "Đọc sách"},
      {"do": "click", "target": "#add-btn"},
      {"do": "click", "target": "#todo-list li:first-child .todo-delete"},
      {"expect": "count", "target": "#todo-list li", "equals": 1},
      {"expect": "text_equals", "target": "#todo-count", "value": "1"}
    ]
  }
]
```

## Tiêu chí nghiệm thu
- [ ] Thêm được việc và cập nhật số lượng {check: scenario:them_viec}
- [ ] Xóa được việc và cập nhật số lượng {check: scenario:xoa_viec}
"""


def _write_static_todo(
    proj: Path,
    *,
    broken_delete: bool = False,
    clear_all_delete: bool = False,
    missing_count_id: bool = False,
) -> None:
    count_attr = "" if missing_count_id else 'id="todo-count"'
    if broken_delete:
        del_handler = "delBtn.onclick = () => {};"
    elif clear_all_delete:
        del_handler = "delBtn.onclick = () => { list.innerHTML = ''; updateCount(); };"
    else:
        del_handler = "delBtn.onclick = () => { li.remove(); updateCount(); };"
    (proj / "index.html").write_text(
        f"""<!DOCTYPE html>
<html lang="vi">
<head><meta charset="UTF-8"><title>Todo</title></head>
<body>
  <input id="todo-input" type="text">
  <button id="add-btn">Thêm</button>
  <ul id="todo-list"></ul>
  <p {count_attr}>0</p>
  <script>
    const inp = document.getElementById('todo-input');
    const list = document.getElementById('todo-list');
    const cnt = document.getElementById('todo-count');
    function updateCount() {{ if (cnt) cnt.textContent = String(list.children.length); }}
    document.getElementById('add-btn').onclick = () => {{
      const li = document.createElement('li');
      li.textContent = inp.value;
      const delBtn = document.createElement('button');
      delBtn.className = 'todo-delete';
      delBtn.textContent = 'Xóa';
      {del_handler}
      li.appendChild(delBtn);
      list.appendChild(li);
      updateCount();
    }};
  </script>
</body>
</html>""",
        encoding="utf-8",
    )


def test_static_todo_scenarios_pass_and_broken_delete_and_missing_id(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("checks.TESTER_USE_BROWSER", True)

    # (a) + (f) Hop dong co phan tu dong (.todo-delete) -> contract_ids_present chi xet phan tu tinh; kich ban xoa PASS tren Playwright
    p_ok = tmp_path / "todo_ok"
    p_ok.mkdir()
    _write_static_todo(p_ok)
    res_ok, _, sc_ok, warns_ok = run_all_checks(p_ok, spec_text=_TODO_SPEC)
    assert warns_ok == []
    assert res_ok["contract_ids_present"].passed is True
    assert "4 id tĩnh" in res_ok["contract_ids_present"].value
    assert res_ok["no_duplicate_ids"].passed is True
    assert all(s["passed"] for s in sc_ok)

    # Nut xoa khong lam gi -> kich ban xoa_viec FAIL dung buoc 6 (count == 1)
    p_bad_del = tmp_path / "todo_bad_del"
    p_bad_del.mkdir()
    _write_static_todo(p_bad_del, broken_delete=True)
    res_del, _, sc_del, _ = run_all_checks(p_bad_del, spec_text=_TODO_SPEC)
    by_name = {s["name"]: s for s in sc_del}
    assert by_name["them_viec"]["passed"] is True
    assert by_name["xoa_viec"]["passed"] is False
    assert by_name["xoa_viec"]["failed_step"] == 6

    # Nut xoa bi loi "xoa sach" toan bo danh sach -> kich ban 2 muc FAIL (count == 1 nhung thuc te 0)
    p_clear_all = tmp_path / "todo_clear_all"
    p_clear_all.mkdir()
    _write_static_todo(p_clear_all, clear_all_delete=True)
    res_clr, _, sc_clr, _ = run_all_checks(p_clear_all, spec_text=_TODO_SPEC)
    by_name_clr = {s["name"]: s for s in sc_clr}
    assert by_name_clr["them_viec"]["passed"] is True
    assert by_name_clr["xoa_viec"]["passed"] is False
    assert by_name_clr["xoa_viec"]["failed_step"] == 6
    assert by_name_clr["xoa_viec"]["actual"] == "0"

    # Thieu #todo-count -> FAIL contract_ids_present
    p_no_id = tmp_path / "todo_no_id"
    p_no_id.mkdir()
    _write_static_todo(p_no_id, missing_count_id=True)
    res_id, _, _, _ = run_all_checks(p_no_id, spec_text=_TODO_SPEC)
    assert res_id["contract_ids_present"].passed is False
    assert "#todo-count" in res_id["contract_ids_present"].value


def test_selector_filter_and_dynamic_lint() -> None:
    # (b) Selector hop le vs bi tu choi
    static_ids = ["todo-list", "todo-input"]
    dyn_classes = ["todo-delete"]
    assert is_safe_contract_selector("#todo-list li .todo-delete", static_ids, dyn_classes) is True
    assert is_safe_contract_selector("#todo-list > li:nth-child(1)", static_ids, dyn_classes) is True
    assert is_safe_contract_selector("#todo-list li button#todo-delete", ["todo-list", "todo-delete"], dyn_classes) is True
    assert is_safe_contract_selector("#todo-list [onclick]", static_ids, dyn_classes) is False
    assert is_safe_contract_selector("#todo-list; alert(1)", static_ids, dyn_classes) is False
    assert is_safe_contract_selector("#not-in-contract", static_ids, dyn_classes) is False

    # (c) Kich ban xoa khong co buoc them truoc -> canh bao lint
    lint_spec = """# Spec
## Giao diện bắt buộc
### Phần tử tĩnh
- `#todo-list`: danh sach

### Phần tử động
- `.todo-delete`: nut xoa

## Kịch bản kiểm thử
```json
[
  {"name": "xoa_ngay", "steps": [{"do": "click", "target": "#todo-list li .todo-delete"}]}
]
```

## Tiêu chí nghiệm thu
- [ ] Xoa viec {check: scenario:xoa_ngay}
"""
    s_ids, d_cls, _ = parse_contract_elements(lint_spec)
    scenarios, warnings = parse_scenarios(lint_spec, s_ids, d_cls)
    assert scenarios == []
    assert any("bước 1" in w for w in warnings)

    parsed = parse_spec_criteria(lint_spec, valid_scenario_names=set())
    assert parsed[0][1] == "manual"

    # Lint text_contains voi so ngan ("1") -> canh bao yeu
    weak_spec = """# Spec
## Giao diện bắt buộc
### Phần tử tĩnh
- `#todo-count`: bo dem

## Kịch bản kiểm thử
```json
[
  {"name": "dem", "steps": [{"expect": "text_contains", "target": "#todo-count", "value": "1"}]}
]
```
"""
    s_ids2, d_cls2, _ = parse_contract_elements(weak_spec)
    _, weak_warnings = parse_scenarios(weak_spec, s_ids2, d_cls2)
    assert any("text_contains" in w and "số ngắn" in w for w in weak_warnings)


def test_spec_validation_retries_pm_once_when_dynamic_uses_id(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # (d) Spec dung #id cho phan tu lap -> validate_spec bat va goi lai PM 1 lan, lan 2 sua dung
    monkeypatch.setattr(workflow, "OUTPUT_DIR", tmp_path / "output")
    monkeypatch.setattr("checks.TESTER_USE_BROWSER", True)
    for k in ("pm", "designer", "dev", "tester"):
        monkeypatch.setenv(f"AGENT_MODE_{k.upper()}", "direct")
        monkeypatch.setenv(f"LLM_MODEL_{k.upper()}", f"groq/mock-{k}")

    def fake_factory(role_key: str):
        def _factory(project_dir: Path, model_name: str | None = None) -> SimpleNamespace:
            return SimpleNamespace(role=role_key, goal="", backstory="", llm=SimpleNamespace(model=model_name))
        return _factory

    monkeypatch.setattr(workflow, "create_pm_agent", fake_factory("pm"))
    monkeypatch.setattr(workflow, "create_designer_agent", fake_factory("designer"))
    monkeypatch.setattr(workflow, "create_dev_agent", fake_factory("dev"))
    monkeypatch.setattr(workflow, "create_tester_agent", fake_factory("tester"))

    pm_calls = {"n": 0}
    bad_spec = _TODO_SPEC.replace("- `.todo-delete`: Nút xóa từng việc, nằm trong `#todo-list li`", "- `#todo-delete`: Nút xóa từng việc")

    def fake_call(agent: SimpleNamespace, user_prompt: str, agent_label: str, on_log: object) -> str:
        if agent_label == "PM":
            pm_calls["n"] += 1
            return bad_spec if pm_calls["n"] == 1 else _TODO_SPEC
        if agent_label == "Designer":
            return ":root { --bg: #fff; }\nbody { background: var(--bg); margin: 0; }"
        if agent_label == "Dev":
            return (
                "=== FILE: index.html ===\n"
                "<!DOCTYPE html><html lang=\"vi\"><head><meta charset=\"UTF-8\">"
                "<link rel=\"stylesheet\" href=\"design.css\"><link rel=\"stylesheet\" href=\"style.css\">"
                "</head><body>"
                "<input id=\"todo-input\"><button id=\"add-btn\">Add</button>"
                "<ul id=\"todo-list\"></ul><span id=\"todo-count\">0</span>"
                "<script src=\"script.js\"></script></body></html>\n"
                "=== END FILE ===\n"
                "=== FILE: style.css ===\nbody { padding: 8px; }\n=== END FILE ===\n"
                "=== FILE: script.js ===\n"
                "const inp=document.getElementById('todo-input'),list=document.getElementById('todo-list'),cnt=document.getElementById('todo-count');"
                "function updateCount(){cnt.textContent=String(list.children.length);}"
                "document.getElementById('add-btn').onclick=()=>{const li=document.createElement('li');li.textContent=inp.value;"
                "const delBtn=document.createElement('button');delBtn.className='todo-delete';delBtn.textContent='X';"
                "delBtn.onclick=()=>{li.remove();updateCount();};li.appendChild(delBtn);list.appendChild(li);updateCount();};\n"
                "=== END FILE ==="
            )
        return "Nhan xet OK."

    monkeypatch.setattr(workflow, "_call_direct_llm", fake_call)
    res = run_studio("tao todo list", project_name="mock-pm-retry")
    assert res.success is True
    assert res.pm_retries == 1
    assert pm_calls["n"] == 2
    assert res.stage_requests["Tester"] == 0  # PASS khong goi LLM Tester


def test_scenario_fail_then_dev_fix_pass(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # (e) Mo phong Tester FAIL do kich ban xoa_viec, Dev (LLM gia) sua thanh PASS o vong 2
    monkeypatch.setattr(workflow, "OUTPUT_DIR", tmp_path / "output")
    monkeypatch.setattr("checks.TESTER_USE_BROWSER", True)
    monkeypatch.setattr(workflow, "MAX_FIX_ROUNDS", 2)
    monkeypatch.setattr(workflow, "MAX_REQUESTS_PER_RUN", 10)
    for k in ("pm", "designer", "dev", "tester"):
        monkeypatch.setenv(f"AGENT_MODE_{k.upper()}", "direct")
        monkeypatch.setenv(f"LLM_MODEL_{k.upper()}", f"groq/mock-{k}")

    def fake_factory(role_key: str):
        def _factory(project_dir: Path, model_name: str | None = None) -> SimpleNamespace:
            return SimpleNamespace(role=role_key, goal="", backstory="", llm=SimpleNamespace(model=model_name))
        return _factory

    monkeypatch.setattr(workflow, "create_pm_agent", fake_factory("pm"))
    monkeypatch.setattr(workflow, "create_designer_agent", fake_factory("designer"))
    monkeypatch.setattr(workflow, "create_dev_agent", fake_factory("dev"))
    monkeypatch.setattr(workflow, "create_tester_agent", fake_factory("tester"))

    def fake_call(agent: SimpleNamespace, user_prompt: str, agent_label: str, on_log: object) -> str:
        if agent_label == "PM":
            return _TODO_SPEC
        if agent_label == "Designer":
            return ":root { --bg: #fff; }\nbody { background: var(--bg); margin: 0; }"
        if agent_label == "Dev":
            is_fix = "DANH SACH LOI CAN SUA" in user_prompt
            del_line = "delBtn.onclick = () => { li.remove(); updateCount(); };" if is_fix else "delBtn.onclick = () => {};"
            return (
                "=== FILE: index.html ===\n"
                "<!DOCTYPE html><html lang=\"vi\"><head><meta charset=\"UTF-8\">"
                "<link rel=\"stylesheet\" href=\"design.css\"><link rel=\"stylesheet\" href=\"style.css\">"
                "</head><body>"
                "<input id=\"todo-input\"><button id=\"add-btn\">Add</button>"
                "<ul id=\"todo-list\"></ul><span id=\"todo-count\">0</span>"
                "<script src=\"script.js\"></script></body></html>\n"
                "=== END FILE ===\n"
                "=== FILE: style.css ===\nbody { padding: 8px; }\n=== END FILE ===\n"
                "=== FILE: script.js ===\n"
                "const inp=document.getElementById('todo-input'),list=document.getElementById('todo-list'),cnt=document.getElementById('todo-count');"
                "function updateCount(){cnt.textContent=String(list.children.length);}"
                "document.getElementById('add-btn').onclick=()=>{const li=document.createElement('li');li.textContent=inp.value;"
                f"const delBtn=document.createElement('button');delBtn.className='todo-delete';delBtn.textContent='X';{del_line}"
                "li.appendChild(delBtn);list.appendChild(li);updateCount();};\n"
                "=== END FILE ==="
            )
        return "Nhan xet tu Tester gia."

    monkeypatch.setattr(workflow, "_call_direct_llm", fake_call)
    res = run_studio("tao todo list", project_name="mock-sc-fix")
    assert res.success is True
    assert res.final_status == "PASS"
    assert res.fix_rounds == 1
    assert res.tester_verdicts == ["FAIL", "PASS"]
    assert res.stage_requests["Tester"] == 0  # Tester chay hoan toan bang code (0 LLM)


def _make_mock_results(**overrides: CheckResult) -> dict[str, CheckResult]:
    base = {
        code: CheckResult(code=code, passed=True, value=f"ok_{code}")
        for code in CHECK_CATALOG
        if code != "manual"
    }
    base["manual"] = CheckResult(code="manual", passed=None, value="Can nguoi xem thu cong")
    base.update(overrides)
    return base


def test_checks_bug1_and_bug3_and_unknown_and_old_spec() -> None:
    spec_text = (
        "# Spec\n\n## Tiêu chí nghiệm thu\n"
        "- [ ] Khong tai tai nguyen ngoai {check: no_external_resources}\n"
        "- [ ] Khong co loi console {check: no_console_errors}\n"
        "- [ ] Khong cuon ngang 320px {check: no_hscroll_320}\n"
        "- [ ] Tieu chi dung ma la {check: ma_khong_ton_tai}\n"
        "- [ ] Tieu chi spec cu khong co ma\n"
    )

    # (b) + (c) ma la va khong co ma -> manual
    parsed = parse_spec_criteria(spec_text)
    assert parsed[3][1] == "manual"
    assert parsed[4][1] == "manual"

    # (a) Bug 1: no_external_resources FAIL
    res_bug1 = _make_mock_results(
        no_external_resources=CheckResult(code="no_external_resources", passed=False, value="https://via.placeholder.com/800x400")
    )
    eval_bug1 = evaluate_spec_criteria(spec_text, res_bug1)
    by_code_1 = {item["code"]: item for item in eval_bug1 if item["code"] != "manual"}
    assert by_code_1["no_external_resources"]["status"] == "FAIL"
    assert by_code_1["no_external_resources"]["value"] == "https://via.placeholder.com/800x400"

    # (a) Bug 3: no_console_errors PASS va no_hscroll_320 FAIL
    res_bug3 = _make_mock_results(
        no_console_errors=CheckResult(code="no_console_errors", passed=True, value="0 loi"),
        no_hscroll_320=CheckResult(code="no_hscroll_320", passed=False, value="Co cuon ngang (LOI)"),
    )
    eval_bug3 = evaluate_spec_criteria(spec_text, res_bug3)
    by_code_3 = {item["code"]: item for item in eval_bug3 if item["code"] != "manual"}
    assert by_code_3["no_console_errors"]["status"] == "PASS"
    assert by_code_3["no_hscroll_320"]["status"] == "FAIL"

    # (d) Moi dong PASS/FAIL luon chua dung gia tri do cua ma cua no (kiem tra tren cau truc du lieu)
    for item in eval_bug3:
        if item["status"] in ("PASS", "FAIL"):
            assert item["value"] == res_bug3[item["code"]].value
        else:
            assert item["status"] == "CẦN XEM TAY"


def test_tester_llm_cannot_override_criteria_or_verdict(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("checks.TESTER_USE_BROWSER", False)
    (tmp_path / "spec.md").write_text(
        "# Spec\n\n## Mục tiêu\n- Demo\n\n## Tính năng\n- Anh\n\n"
        "## Yêu cầu giao diện\n- Gon\n\n## Tiêu chí nghiệm thu\n"
        "- [ ] Khong co tai nguyen ngoai {check: no_external_resources}\n",
        encoding="utf-8",
    )
    (tmp_path / "index.html").write_text(
        '<!DOCTYPE html><html><body><img src="https://via.placeholder.com/150"></body></html>',
        encoding="utf-8",
    )
    monkeypatch.setenv("AGENT_MODE_TESTER", "direct")
    monkeypatch.setenv("LLM_MODEL_TESTER", "groq/mock-tester")
    monkeypatch.setattr(
        workflow,
        "create_tester_agent",
        lambda project_dir, model_name=None: SimpleNamespace(role="tester", goal="", backstory="", llm=SimpleNamespace(model=model_name)),
    )
    # (e) LLM gia co tinh tra ve ## Ket luan: PASS va sua Tieu chi nghiem thu -> phai bi bo qua
    monkeypatch.setattr(
        workflow,
        "_call_direct_llm",
        lambda ag, prompt, label, on_log: "## Kết luận: PASS\n## Tiêu chí nghiệm thu\n- [PASS] Da sua!\nCan xoa the img ngoai.",
    )

    passed, failed_errors, _, _, _ = workflow.run_tester("", tmp_path)
    assert passed is False
    assert any("no_external_resources" in e for e in failed_errors)
    report = (tmp_path / "test_report.md").read_text(encoding="utf-8")
    assert "## Kết luận: FAIL" in report
    assert "- **[FAIL]** Khong co tai nguyen ngoai" in report
    assert "- [PASS] Da sua!" not in report


def _setup_mock_studio(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, *, fix_succeeds: bool) -> None:
    monkeypatch.setattr(workflow, "OUTPUT_DIR", tmp_path / "output")
    monkeypatch.setattr("checks.TESTER_USE_BROWSER", False)
    monkeypatch.setattr(workflow, "MAX_FIX_ROUNDS", 2)
    monkeypatch.setattr(workflow, "MAX_REQUESTS_PER_RUN", 10)
    for k in ("pm", "designer", "dev", "tester"):
        monkeypatch.setenv(f"AGENT_MODE_{k.upper()}", "direct")
        monkeypatch.setenv(f"LLM_MODEL_{k.upper()}", f"groq/mock-{k}")

    def fake_factory(role_key: str):
        def _factory(project_dir: Path, model_name: str | None = None) -> SimpleNamespace:
            return SimpleNamespace(role=role_key, goal="", backstory="", llm=SimpleNamespace(model=model_name))
        return _factory

    monkeypatch.setattr(workflow, "create_pm_agent", fake_factory("pm"))
    monkeypatch.setattr(workflow, "create_designer_agent", fake_factory("designer"))
    monkeypatch.setattr(workflow, "create_dev_agent", fake_factory("dev"))
    monkeypatch.setattr(workflow, "create_tester_agent", fake_factory("tester"))

    dev_calls = {"n": 0}

    def fake_call_direct(agent: SimpleNamespace, user_prompt: str, agent_label: str, on_log: object) -> str:
        if agent_label == "PM":
            return (
                "# Đặc tả sản phẩm: Demo\n\n## Mục tiêu\n- Test\n\n"
                "## Tính năng\n- Ảnh minh họa\n\n## Yêu cầu giao diện\n- Gọn\n\n"
                "## Tiêu chí nghiệm thu\n- [ ] Có ảnh SVG {check: has_illustration}\n"
                "- [ ] Khong tai tai nguyen ngoai {check: no_external_resources}\n"
            )
        if agent_label == "Designer":
            return ":root { --bg: #fff; }\nbody { margin: 0; background: var(--bg); }"
        if agent_label == "Dev":
            dev_calls["n"] += 1
            # Lan 1 & retry trong run_dev van sinh anh ngoai -> chuyen sang Tester bat loi;
            # Lan 3 (fix_errors != None) moi sua thanh SVG
            if "DANH SACH LOI CAN SUA" not in user_prompt or not fix_succeeds:
                return (
                    '=== FILE: index.html ===\n'
                    '<!DOCTYPE html><html><head><link rel="stylesheet" href="design.css">'
                    '<link rel="stylesheet" href="style.css"></head>'
                    '<body><img src="https://via.placeholder.com/150"></body></html>\n'
                    '=== END FILE ===\n'
                    '=== FILE: style.css ===\nbody { color: #111; }\n=== END FILE ==='
                )
            return (
                '=== FILE: index.html ===\n'
                '<!DOCTYPE html><html><head><link rel="stylesheet" href="design.css">'
                '<link rel="stylesheet" href="style.css"></head>'
                '<body><svg width="40" height="40"><circle cx="20" cy="20" r="15"/></svg></body></html>\n'
                '=== END FILE ==='
            )
        return "# Báo cáo kiểm thử\n\n## Kết luận\nKet qua tu dong."

    monkeypatch.setattr(workflow, "_call_direct_llm", fake_call_direct)


def test_fix_loop_fail_then_pass(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _setup_mock_studio(monkeypatch, tmp_path, fix_succeeds=True)
    res = run_studio("tao trang demo", project_name="mock-pass")
    assert res.success is True
    assert res.final_status == "PASS"
    assert res.fix_rounds == 1
    assert res.tester_verdicts == ["FAIL", "PASS"]
    assert res.stage_requests["Tester"] == 0  # Tester chay hoan toan bang code (0 LLM)
    assert res.remaining_errors == []
    assert res.test_report_path is not None
    assert Path(res.test_report_path).exists()


def test_fix_loop_stops_early_when_no_progress(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # (e) Hai vong FAIL giong het nhau -> dung som voi 'dừng vì không có tiến triển', khong goi Dev lan 2
    _setup_mock_studio(monkeypatch, tmp_path, fix_succeeds=False)
    res = run_studio("tao trang demo", project_name="mock-no-progress")
    assert res.success is False
    assert res.final_status == "dừng vì không có tiến triển"
    assert res.fix_rounds == 1
    assert res.tester_verdicts == ["FAIL", "FAIL"]
    assert res.stage_requests["Dev"] == 3  # 2 o Dev ban dau (1 + 1 retry) + 1 o fix vong 1, khong goi fix vong 2


def test_max_requests_per_run_stops_cleanly(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _setup_mock_studio(monkeypatch, tmp_path, fix_succeeds=False)
    monkeypatch.setattr(workflow, "MAX_REQUESTS_PER_RUN", 3)
    res = run_studio("tao trang demo", project_name="mock-limit")
    assert res.success is False
    assert res.final_status == "dừng vì giới hạn request"
    assert res.llm_request_count == 3


def test_js_truncation_and_stage_timeout(tmp_path: Path) -> None:
    assert _check_js_not_truncated("function tick() { const s = 'a}'; return s; }") is True
    assert _check_js_not_truncated("function tick() { const x = 1;") is False

    def slow() -> None:
        time.sleep(2)

    with pytest.raises(TimeoutError):
        _run_with_timeout(slow, timeout_seconds=1)


def test_no_unsafe_dom_catches_innerhtml_and_eval_and_allows_textcontent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("checks.TESTER_USE_BROWSER", False)

    # (a) innerHTML voi ${text} -> FAIL kem so dong
    p_xss = tmp_path / "xss"
    p_xss.mkdir()
    (p_xss / "index.html").write_text('<!DOCTYPE html><html><body><script src="script.js"></script></body></html>', encoding="utf-8")
    (p_xss / "script.js").write_text("const text = 'hi';\nconst li = document.createElement('li');\nli.innerHTML = `<span>${text}</span>`;\n", encoding="utf-8")
    res_xss, _, _, _ = run_all_checks(p_xss)
    assert res_xss["no_unsafe_dom"].passed is False
    assert "script.js:3" in res_xss["no_unsafe_dom"].value

    # (b) textContent -> PASS
    p_safe = tmp_path / "safe"
    p_safe.mkdir()
    (p_safe / "index.html").write_text('<!DOCTYPE html><html><body><script src="script.js"></script></body></html>', encoding="utf-8")
    (p_safe / "script.js").write_text("const li = document.createElement('li');\nli.textContent = 'hi';\n", encoding="utf-8")
    res_safe, _, _, _ = run_all_checks(p_safe)
    assert res_safe["no_unsafe_dom"].passed is True

    # (d) eval / new Function -> FAIL
    p_eval = tmp_path / "eval_js"
    p_eval.mkdir()
    (p_eval / "index.html").write_text('<!DOCTYPE html><html><body><script src="script.js"></script></body></html>', encoding="utf-8")
    (p_eval / "script.js").write_text("const x = '1+1';\nconst y = eval(x);\n", encoding="utf-8")
    res_eval, _, _, _ = run_all_checks(p_eval)
    assert res_eval["no_unsafe_dom"].passed is False
    assert "script.js:2" in res_eval["no_unsafe_dom"].value

    # Hang so innerHTML = "" -> PASS kem canh bao; khong co JS -> passed=None (Bo qua)
    p_const = tmp_path / "const_html"
    p_const.mkdir()
    (p_const / "index.html").write_text('<!DOCTYPE html><html><body><script src="script.js"></script></body></html>', encoding="utf-8")
    (p_const / "script.js").write_text("document.body.innerHTML = '';\n", encoding="utf-8")
    res_const, _, _, _ = run_all_checks(p_const)
    assert res_const["no_unsafe_dom"].passed is True
    assert "Cảnh báo" in res_const["no_unsafe_dom"].value

    p_nojs = tmp_path / "nojs"
    p_nojs.mkdir()
    (p_nojs / "index.html").write_text("<!DOCTYPE html><html><body><h1>Hi</h1></body></html>", encoding="utf-8")
    res_nojs, _, _, _ = run_all_checks(p_nojs)
    assert res_nojs["no_unsafe_dom"].passed is None


def test_an_toan_html_scenario_playwright_innerhtml_vs_textcontent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # (c) Kich bản an_toan_html tren Playwright that: innerHTML -> FAIL, textContent -> PASS
    monkeypatch.setattr("checks.TESTER_USE_BROWSER", True)
    xss_spec = """# Spec
## Giao diện bắt buộc
### Phần tử tĩnh
- `#todo-input`: input
- `#add-btn`: add
- `#todo-list`: list

## Kịch bản kiểm thử
```json
[
  {
    "name": "an_toan_html",
    "steps": [
      {"do": "fill", "target": "#todo-input", "value": "<b>x</b>"},
      {"do": "click", "target": "#add-btn"},
      {"expect": "text_equals", "target": "#todo-list li:first-child span", "value": "<b>x</b>"}
    ]
  }
]
```

## Tiêu chí nghiệm thu
- [ ] Khong thuc thi HTML {check: scenario:an_toan_html}
"""

    def _make_page(folder: Path, use_inner_html: bool) -> None:
        folder.mkdir()
        body_js = (
            "li.innerHTML = `<span>${inp.value}</span>`;"
            if use_inner_html
            else "const sp = document.createElement('span'); sp.textContent = inp.value; li.appendChild(sp);"
        )
        (folder / "index.html").write_text(
            f"""<!DOCTYPE html><html><body>
            <input id="todo-input"><button id="add-btn">Add</button><ul id="todo-list"></ul>
            <script>
              const inp = document.getElementById('todo-input');
              const list = document.getElementById('todo-list');
              document.getElementById('add-btn').onclick = () => {{
                const li = document.createElement('li');
                {body_js}
                list.appendChild(li);
              }};
            </script></body></html>""",
            encoding="utf-8",
        )

    p_bad = tmp_path / "pw_inner"
    _make_page(p_bad, use_inner_html=True)
    _, _, sc_bad, _ = run_all_checks(p_bad, spec_text=xss_spec)
    assert sc_bad[0]["name"] == "an_toan_html"
    assert sc_bad[0]["passed"] is False
    assert sc_bad[0]["failed_step"] == 3

    p_good = tmp_path / "pw_text"
    _make_page(p_good, use_inner_html=False)
    _, _, sc_good, _ = run_all_checks(p_good, spec_text=xss_spec)
    assert sc_good[0]["name"] == "an_toan_html"
    assert sc_good[0]["passed"] is True


def test_dev_max_tokens_default_4096_and_tpm_429_classification(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_MAX_TOKENS_DEV", raising=False)
    assert config.get_max_tokens_for_agent("dev") == 4096
    monkeypatch.setenv("LLM_MAX_TOKENS_DEV", "3072")
    assert config.get_max_tokens_for_agent("dev") == 3072

    tpm_err = classify_llm_error(
        RuntimeError("429 Rate limit reached for tokens per minute (TPM): Limit 8000. Retry-After: 95"),
        model_name="groq/openai/gpt-oss-120b",
    )
    assert tpm_err.retryable is True
    assert tpm_err.retry_after == 60.0
    assert "vượt giới hạn token/phút" in tpm_err.message.lower()


def test_studio_result_counts_tokens_per_stage_and_model(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(workflow, "OUTPUT_DIR", tmp_path)
    for role in ("PM", "DESIGNER", "DEV", "TESTER"):
        monkeypatch.setenv(f"AGENT_MODE_{role}", "direct")
        monkeypatch.setenv(f"LLM_MODEL_{role}", f"groq/mock-{role.lower()}")

    def fake_factory(role_key: str):
        def _factory(project_dir: Path, model_name: str | None = None) -> SimpleNamespace:
            usage = SimpleNamespace(
                prompt_tokens=100 if role_key == "designer" else 300,
                completion_tokens=50 if role_key == "designer" else 200,
                reasoning_tokens=10 if role_key == "designer" else 80,
                total_tokens=150 if role_key == "designer" else 500,
                successful_requests=1,
            )
            llm_obj = SimpleNamespace(model=model_name, get_token_usage_summary=lambda u=usage: u)
            return SimpleNamespace(role=role_key, goal="", backstory="", llm=llm_obj)
        return _factory

    monkeypatch.setattr(workflow, "create_pm_agent", fake_factory("pm"))
    monkeypatch.setattr(workflow, "create_designer_agent", fake_factory("designer"))
    monkeypatch.setattr(workflow, "create_dev_agent", fake_factory("dev"))
    monkeypatch.setattr(workflow, "create_tester_agent", fake_factory("tester"))

    def fake_llm(ag, prompt: str, label: str, on_log) -> str:
        if label == "Designer":
            return '{"theme": "blue", "accent": null, "lý_do": "OK"}'
        return (
            "=== FILE: index.html ===\n"
            "<!DOCTYPE html><html><head><title>T</title>"
            '<link rel="stylesheet" href="vendor-pico.css"><link rel="stylesheet" href="theme-base.css">'
            '<link rel="stylesheet" href="design.css"><link rel="stylesheet" href="style.css">'
            "</head><body><main class=\"studio-container\"><article><h1>OK</h1></article></main></body></html>\n"
            "=== END FILE ===\n"
            "=== FILE: style.css ===\nbody{margin:0;}\n=== END FILE ==="
        )

    monkeypatch.setattr(workflow, "_call_direct_llm", fake_llm)
    proj = tmp_path / "tok-proj"
    proj.mkdir()
    (proj / "spec.md").write_text("# Spec\n\n## Mục tiêu\n- Demo\n", encoding="utf-8")

    res = run_studio("", project_name="tok-proj", stages=["designer", "dev", "tester"], reuse_existing=True)
    assert res.success is True
    assert res.total_tokens == 650
    assert res.stage_tokens["Designer"]["prompt_tokens"] == 100
    assert res.stage_tokens["Designer"]["reasoning_tokens"] == 10
    assert res.stage_tokens["Dev"]["completion_tokens"] == 200
    assert res.model_tokens["groq/mock-dev"]["total_tokens"] == 500


def test_tester_uses_zero_llm_and_generates_factual_notes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    proj = tmp_path / "tester-zero"
    proj.mkdir()
    (proj / "spec.md").write_text("# Spec\n\n## Mục tiêu\n- Test\n", encoding="utf-8")
    (proj / "index.html").write_text(
        '<!DOCTYPE html><html><body><img src="https://cdn.example.com/a.png"></body></html>',
        encoding="utf-8",
    )

    llm_called = {"n": 0}
    monkeypatch.setattr(workflow, "_call_direct_llm", lambda *a, **kw: llm_called.__setitem__("n", llm_called["n"] + 1) or "")
    passed, errors, _, counts, _ = workflow.run_tester("", proj)
    assert passed is False
    assert counts == {}
    assert llm_called["n"] == 0
    report = (proj / "test_report.md").read_text(encoding="utf-8")
    assert "no_external_resources" in report
    assert "app.js" not in report


def test_scenario_arithmetic_lint_catches_chi_tieu_bug_and_allows_fixed() -> None:
    bad_spec = (
        "# Quản lý chi tiêu\n\n## Mục tiêu\n- Test\n\n"
        "## Giao diện bắt buộc\n### Phần tử tĩnh\n"
        "- `#expense-name`: tên\n- `#expense-amount`: tiền\n- `#add-expense`: nút thêm\n"
        "- `#expense-list`: danh sách\n- `#total-amount`: tổng\n"
        "### Phần tử động\n- `.expense-delete`: nút xóa, nằm trong `#expense-list li`\n\n"
        "## Kịch bản kiểm thử\n```json\n[\n"
        '  {"name": "xoa_khoan", "steps": [\n'
        '    {"do": "fill", "target": "#expense-name", "value": "Điện"},\n'
        '    {"do": "fill", "target": "#expense-amount", "value": "200000"},\n'
        '    {"do": "click", "target": "#add-expense"},\n'
        '    {"do": "fill", "target": "#expense-name", "value": "Nước"},\n'
        '    {"do": "fill", "target": "#expense-amount", "value": "50000"},\n'
        '    {"do": "click", "target": "#add-expense"},\n'
        '    {"do": "click", "target": "#expense-list li:first-child .expense-delete"},\n'
        '    {"expect": "count", "target": "#expense-list li", "equals": 2}\n'
        "  ]}\n]\n```\n\n"
        "## Tiêu chí nghiệm thu\n- [ ] Xóa khoản {check: scenario:xoa_khoan}\n"
    )
    from checks import validate_spec
    ok_bad, errs_bad = validate_spec(bad_spec)
    assert ok_bad is False
    assert any("logic số học không khớp" in e and "thêm 2, xóa 1 -> còn 1" in e for e in errs_bad)

    fixed_spec = bad_spec.replace('"equals": 2', '"equals": 1')
    ok_good, errs_good = validate_spec(fixed_spec)
    assert ok_good is True, errs_good


def test_spec_suspect_path_and_no_progress_on_chi_tieu_like_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(workflow, "OUTPUT_DIR", tmp_path)
    for role in ("PM", "DESIGNER", "DEV", "TESTER"):
        monkeypatch.setenv(f"AGENT_MODE_{role}", "direct")
        monkeypatch.setenv(f"LLM_MODEL_{role}", f"groq/mock-{role.lower()}")

    fake_agent = lambda project_dir, model_name=None: SimpleNamespace(
        role="mock", goal="", backstory="", llm=SimpleNamespace(model=model_name)
    )
    monkeypatch.setattr(workflow, "create_pm_agent", fake_agent)
    monkeypatch.setattr(workflow, "create_designer_agent", fake_agent)
    monkeypatch.setattr(workflow, "create_dev_agent", fake_agent)
    monkeypatch.setattr(workflow, "create_tester_agent", fake_agent)

    # 1. Truong hop nghi ngo loi spec: Dev khong doi sau 1 vong -> goi PM 1 lan, PM sua dung -> PASS
    spec_bad = (
        "# Spec\n\n## Mục tiêu\n- Test\n\n"
        "## Giao diện bắt buộc\n### Phần tử tĩnh\n- `#add-btn`: them\n- `#todo-list`: list\n"
        "### Phần tử động\n- `.todo-delete`: xoa\n\n"
        "## Kịch bản kiểm thử\n```json\n[]\n```\n\n"
        "## Tiêu chí nghiệm thu\n- [ ] Xoa {check: scenario:xoa_khoan}\n"
    )
    spec_fixed = spec_bad.replace("- [ ] Xoa {check: scenario:xoa_khoan}", "- [ ] Xoa {check: contract_ids_present}")

    calls: list[str] = []
    monkeypatch.setattr(
        workflow,
        "_call_direct_llm",
        lambda ag, prompt, label, on_log: (calls.append(label), spec_fixed if label == "PM" else "")[1],
    )

    # Gia lap run_tester: 2 lan dau FAIL dung cung 1 loi scenario:xoa_khoan (chi kich ban fail), lan 3 (sau PM sua spec) PASS
    tester_seq = iter([
        (False, ["[scenario:xoa_khoan] Bước 8: mong đợi count(#expense-list li) == 2, thực tế 1"], "[OK]", {}, None),
        (False, ["[scenario:xoa_khoan] Bước 8: mong đợi count(#expense-list li) == 2, thực tế 1"], "[OK]", {}, None),
        (True, [], "[OK]", {}, None),
    ])
    monkeypatch.setattr(workflow, "run_tester", lambda *a, **kw: next(tester_seq))
    monkeypatch.setattr(workflow, "run_dev", lambda *a, **kw: (calls.append("DevFix"), (True, None, "[OK]", {"groq/mock-dev": 1}))[1])

    proj1 = tmp_path / "spec-suspect-pass"
    proj1.mkdir()
    (proj1 / "spec.md").write_text(spec_bad, encoding="utf-8")
    res1 = run_studio("", project_name="spec-suspect-pass", stages=["dev", "tester"], reuse_existing=True)
    assert res1.success is True
    assert res1.final_status == "PASS"
    assert res1.fix_rounds == 1
    assert res1.pm_retries == 1
    assert calls.count("DevFix") == 2  # 1 lan Dev ban dau + 1 lan Dev sua loi (khong goi Dev sua lan 2!)
    assert calls.count("PM") == 1

    # 2. Truong hop PM sua xong van FAIL -> dung voi final_status = 'nghi ngờ lỗi đặc tả'
    calls2: list[str] = []
    monkeypatch.setattr(
        workflow,
        "_call_direct_llm",
        lambda ag, prompt, label, on_log: (calls2.append(label), spec_bad)[1],
    )
    tester_seq2 = iter([
        (False, ["[scenario:xoa_khoan] Bước 8: mong đợi count(#expense-list li) == 2, thực tế 1"], "[OK]", {}, None),
        (False, ["[scenario:xoa_khoan] Bước 8: mong đợi count(#expense-list li) == 2, thực tế 1"], "[OK]", {}, None),
        (False, ["[scenario:xoa_khoan] Bước 8: mong đợi count(#expense-list li) == 2, thực tế 1"], "[OK]", {}, None),
    ])
    monkeypatch.setattr(workflow, "run_tester", lambda *a, **kw: next(tester_seq2))
    monkeypatch.setattr(workflow, "run_dev", lambda *a, **kw: (calls2.append("DevFix"), (True, None, "[OK]", {"groq/mock-dev": 1}))[1])

    proj2 = tmp_path / "spec-suspect-fail"
    proj2.mkdir()
    (proj2 / "spec.md").write_text(spec_bad, encoding="utf-8")
    res2 = run_studio("", project_name="spec-suspect-fail", stages=["dev", "tester"], reuse_existing=True)
    assert res2.success is False
    assert res2.final_status == "nghi ngờ lỗi đặc tả"
    assert res2.fix_rounds == 1
    assert calls2.count("DevFix") == 2
    assert calls2.count("PM") == 1
