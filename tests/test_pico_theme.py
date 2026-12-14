"""Unit tests cho nen Pico.css, theme_base.css, data: URI, install_base_assets, tuong phan va 3 trang mau."""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from playwright.sync_api import sync_playwright

import workflow
from checks import _run_playwright_measurements, contrast_ratio_rgb, parse_css_rgb, run_all_checks
from config import BASE_DIR
from tools.run_tool import _extract_css_refs, check_html_file
from workflow import install_base_assets


def _luminance(hex_color: str) -> float:
    h = hex_color.lstrip("#")
    rgb = [int(h[i : i + 2], 16) / 255.0 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def _contrast_ratio(c1: str, c2: str) -> float:
    l1, l2 = _luminance(c1), _luminance(c2)
    return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)


def test_vendor_pico_css_no_external_resources_and_data_uri_allowed(tmp_path: Path) -> None:
    pico_path = BASE_DIR / "assets" / "vendor" / "pico.min.css"
    theme_path = BASE_DIR / "assets" / "theme_base.css"
    assert pico_path.exists()
    assert theme_path.exists()
    assert (BASE_DIR / "assets" / "vendor" / "LICENSE").exists()
    assert (BASE_DIR / "assets" / "vendor" / "VERSION").exists()

    pico_css = pico_path.read_text(encoding="utf-8")
    assert "@import" not in pico_css.lower()
    refs = _extract_css_refs(pico_css)
    assert all(r.lower().startswith("data:") for r in refs)

    # Kiem tra data: URI chua http://www.w3.org/2000/svg khong bi bao loi oan
    proj = tmp_path / "data_uri_ok"
    proj.mkdir()
    (proj / "vendor-pico.css").write_text(pico_css, encoding="utf-8")
    (proj / "index.html").write_text(
        '<!DOCTYPE html><html><head><link rel="stylesheet" href="vendor-pico.css">'
        "<style>i{background:url(\"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg'%3E%3C/svg%3E\")}</style>"
        "</head><body><h1>OK</h1></body></html>",
        encoding="utf-8",
    )
    assert check_html_file(proj, "index.html").startswith("[OK]")

    # Nhung url(https://...) va @import // van bi bat loi
    (proj / "bad.css").write_text('@import "//cdn.example.com/a.css"; body{bg:url("https://evil.com/x.png")}', encoding="utf-8")
    (proj / "bad.html").write_text(
        '<!DOCTYPE html><html><head><link rel="stylesheet" href="bad.css"></head><body><h1>Bad</h1></body></html>',
        encoding="utf-8",
    )
    res_bad = check_html_file(proj, "bad.html")
    assert res_bad.startswith("[LOI HTML]")
    assert "Tai nguyen ngoai" in res_bad


def test_install_base_assets_and_llm_cannot_overwrite(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()
    installed = install_base_assets(proj)
    assert set(installed) == {"vendor-pico.css", "theme-base.css"}
    orig_pico = (proj / "vendor-pico.css").read_text(encoding="utf-8")
    orig_base = (proj / "theme-base.css").read_text(encoding="utf-8")

    (proj / "spec.md").write_text("# Spec\n\n## Mục tiêu\n- Demo\n", encoding="utf-8")
    monkeypatch.setenv("AGENT_MODE_DEV", "direct")
    monkeypatch.setenv("LLM_MODEL_DEV", "groq/mock-dev")
    monkeypatch.setattr(
        workflow,
        "create_dev_agent",
        lambda project_dir, model_name=None: SimpleNamespace(role="dev", goal="", backstory="", llm=SimpleNamespace(model=model_name)),
    )
    monkeypatch.setattr(
        workflow,
        "_call_direct_llm",
        lambda ag, prompt, label, on_log: (
            "=== FILE: vendor-pico.css ===\n/* hacked */\n=== END FILE ===\n"
            "=== FILE: theme-base.css ===\n/* hacked */\n=== END FILE ===\n"
            "=== FILE: index.html ===\n<!DOCTYPE html><html><body><h1>Hi</h1></body></html>\n=== END FILE ==="
        ),
    )

    logs: list[str] = []
    ok, _, _, _ = workflow.run_dev("", proj, on_log=lambda a, m: logs.append(m))
    assert ok is True
    assert (proj / "vendor-pico.css").read_text(encoding="utf-8") == orig_pico
    assert (proj / "theme-base.css").read_text(encoding="utf-8") == orig_base
    assert any("bảo vệ" in m or "bao ve" in m for m in logs)


def test_all_theme_palettes_meet_wcag_contrast_4_5() -> None:
    themes = {
        "blue_light":   {"bg": "#f8fafc", "card": "#ffffff", "text": "#0f172a", "primary": "#1d4ed8", "pbg": "#1d4ed8", "pinv": "#ffffff"},
        "blue_dark":    {"bg": "#0b1120", "card": "#111827", "text": "#f1f5f9", "primary": "#60a5fa", "pbg": "#2563eb", "pinv": "#ffffff"},
        "green_light":  {"bg": "#f6fbf8", "card": "#ffffff", "text": "#0f2419", "primary": "#15803d", "pbg": "#15803d", "pinv": "#ffffff"},
        "green_dark":   {"bg": "#07170f", "card": "#0f2419", "text": "#ecfdf5", "primary": "#4ade80", "pbg": "#166534", "pinv": "#ffffff"},
        "purple_light": {"bg": "#faf7ff", "card": "#ffffff", "text": "#1e1338", "primary": "#6d28d9", "pbg": "#6d28d9", "pinv": "#ffffff"},
        "purple_dark":  {"bg": "#120b24", "card": "#1b1233", "text": "#f5f3ff", "primary": "#c084fc", "pbg": "#6d28d9", "pinv": "#ffffff"},
        "orange_light": {"bg": "#fffaf5", "card": "#ffffff", "text": "#271509", "primary": "#c2410c", "pbg": "#c2410c", "pinv": "#ffffff"},
        "orange_dark":  {"bg": "#1c1109", "card": "#29190d", "text": "#fff7ed", "primary": "#fb923c", "pbg": "#c2410c", "pinv": "#ffffff"},
    }
    for name, t in themes.items():
        assert _contrast_ratio(t["text"], t["bg"]) >= 4.5, f"{name} text/bg"
        assert _contrast_ratio(t["text"], t["card"]) >= 4.5, f"{name} text/card"
        assert _contrast_ratio(t["pinv"], t["pbg"]) >= 4.5, f"{name} inv/btn"
        assert _contrast_ratio(t["primary"], t["bg"]) >= 4.5, f"{name} pri/bg"


def test_sample_pages_no_hscroll_at_320_375_1280_and_static_checks() -> None:
    samples_dir = BASE_DIR / "tests" / "samples"
    for html_file in ("todo.html", "intro.html", "form.html"):
        res = check_html_file(samples_dir, html_file)
        assert res.startswith("[OK]"), f"{html_file}: {res}"

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            for html_file in ("todo.html", "intro.html", "form.html"):
                uri = (samples_dir / html_file).as_uri()
                for width in (320, 375, 1280):
                    page.set_viewport_size({"width": width, "height": 720})
                    page.goto(uri, wait_until="load")
                    page.wait_for_timeout(100)
                    hscroll = page.evaluate("document.documentElement.scrollWidth > window.innerWidth")
                    assert hscroll is False, f"{html_file} bi cuon ngang o {width}px"
        finally:
            browser.close()


def _hex_to_rgb(hex_c: str) -> tuple[int, int, int]:
    h = hex_c.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _rgb_close(actual_rgb_str: str, expected_hex: str, tol: int = 2) -> bool:
    actual = parse_css_rgb(actual_rgb_str)
    if actual is None:
        return False
    exp = _hex_to_rgb(expected_hex)
    return all(abs(a - e) <= tol for a, e in zip(actual, exp))


def test_computed_theme_colors_and_real_contrast_via_playwright() -> None:
    samples_dir = BASE_DIR / "tests" / "samples"
    theme_specs = {
        "blue_light": ("light", "#1d4ed8", "#f8fafc", "#0f172a", """
            :root:not([data-theme="dark"]), [data-theme="light"] {
              --pico-background-color:#f8fafc; --pico-color:#0f172a;
              --pico-primary:#1d4ed8; --pico-primary-background:#1d4ed8; --pico-primary-inverse:#ffffff;
            }"""),
        "green_light": ("light", "#15803d", "#f6fbf8", "#0f2419", """
            :root:not([data-theme="dark"]), [data-theme="light"] {
              --pico-background-color:#f6fbf8; --pico-color:#0f2419;
              --pico-primary:#15803d; --pico-primary-background:#15803d; --pico-primary-inverse:#ffffff;
            }"""),
        "purple_light": ("light", "#6d28d9", "#faf7ff", "#1e1338", """
            :root:not([data-theme="dark"]), [data-theme="light"] {
              --pico-background-color:#faf7ff; --pico-color:#1e1338;
              --pico-primary:#6d28d9; --pico-primary-background:#6d28d9; --pico-primary-inverse:#ffffff;
            }"""),
        "orange_light": ("light", "#c2410c", "#fffaf5", "#271509", """
            :root:not([data-theme="dark"]), [data-theme="light"] {
              --pico-background-color:#fffaf5; --pico-color:#271509;
              --pico-primary:#c2410c; --pico-primary-background:#c2410c; --pico-primary-inverse:#ffffff;
            }"""),
        "purple_dark": ("dark", "#6d28d9", "#120b24", "#f5f3ff", """
            :root[data-theme="dark"], [data-theme="dark"] {
              --pico-background-color:#120b24; --pico-color:#f5f3ff;
              --pico-primary:#c084fc; --pico-primary-background:#6d28d9; --pico-primary-inverse:#ffffff;
            }"""),
    }

    seen_btn_bgs: set[str] = set()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 720})
            for name, (mode, exp_btn, exp_bg, exp_text, css_block) in theme_specs.items():
                page.goto((samples_dir / "todo.html").as_uri(), wait_until="load")
                page.evaluate(f"document.documentElement.setAttribute('data-theme', '{mode}')")
                page.add_style_tag(content=css_block + "\n*, *::before, *::after { transition: none !important; animation: none !important; }")
                page.wait_for_timeout(150)

                comp = page.evaluate("""(() => {
                    const html = getComputedStyle(document.documentElement);
                    const btn = getComputedStyle(document.getElementById('add-btn'));
                    const badge = getComputedStyle(document.querySelector('.badge'));
                    return { bg: html.backgroundColor, text: html.color, btnBg: btn.backgroundColor, btnText: btn.color, badgeBg: badge.backgroundColor };
                })()""")

                assert _rgb_close(comp["btnBg"], exp_btn), f"{name}: btnBg={comp['btnBg']} != {exp_btn}"
                assert _rgb_close(comp["badgeBg"], exp_btn), f"{name}: badgeBg={comp['badgeBg']} != {exp_btn}"
                assert _rgb_close(comp["bg"], exp_bg), f"{name}: bg={comp['bg']} != {exp_bg}"
                assert _rgb_close(comp["text"], exp_text), f"{name}: text={comp['text']} != {exp_text}"
                if name.endswith("_light"):
                    seen_btn_bgs.add(comp["btnBg"])

                cr_text_bg = contrast_ratio_rgb(parse_css_rgb(comp["text"]), parse_css_rgb(comp["bg"]))
                cr_btn = contrast_ratio_rgb(parse_css_rgb(comp["btnText"]), parse_css_rgb(comp["btnBg"]))
                assert cr_text_bg >= 4.5, f"{name} text/bg contrast {cr_text_bg:.2f} < 4.5"
                assert cr_btn >= 4.5, f"{name} btn contrast {cr_btn:.2f} < 4.5"
        finally:
            browser.close()

    assert len(seen_btn_bgs) == 4, "4 chu de sang phai co 4 mau nut khac nhau"


def test_designer_json_parsing_fallback_and_bad_accent_warning() -> None:
    from theme_generator import build_design_css, parse_designer_json

    theme, accent, reason, warns = parse_designer_json('{"theme": "green", "accent": null, "lý_do": "Tai chinh"}')
    assert theme == "green"
    assert accent is None
    assert "Tai chinh" in reason
    assert warns == []
    css, css_warns = build_design_css(theme, accent=accent)
    assert "#15803d" in css
    assert css_warns == []

    # JSON sai hoac chu de la -> fallback blue
    t_bad, a_bad, _, w_bad = parse_designer_json("not json at all")
    assert t_bad == "blue"
    assert a_bad is None
    assert len(w_bad) == 1

    t_unk, _, _, w_unk = parse_designer_json('{"theme": "neon-pink", "accent": null}')
    assert t_unk == "blue"
    assert any("neon-pink" in w for w in w_unk)

    # Accent tuong phan kem (#cccccc) -> bi bo kem canh bao
    css_acc, warns_acc = build_design_css("purple", accent="#cccccc")
    assert len(warns_acc) == 1
    assert "tuong phan" in warns_acc[0].lower()
    assert "#6d28d9" in css_acc


def test_contrast_ok_fails_on_light_gray_text_and_passes_on_pico_sample(tmp_path: Path) -> None:
    from checks import run_all_checks
    from theme_generator import build_design_css

    # Trang xau: chu xam nhat #cccccc tren nen trang #ffffff -> contrast_ok FAIL
    bad_dir = tmp_path / "bad_contrast"
    bad_dir.mkdir()
    (bad_dir / "index.html").write_text(
        '<!DOCTYPE html><html><head><title>Bad</title></head>'
        '<body style="background:#ffffff;color:#cccccc;">'
        '<p style="color:#cccccc;">Chu mo nhat kho doc</p></body></html>',
        encoding="utf-8",
    )
    res_bad, _, _, _ = run_all_checks(bad_dir, spec_text="# Spec\n\n## Mục tiêu\n- Test\n")
    assert res_bad["contrast_ok"].passed is False
    assert "<4.5" in res_bad["contrast_ok"].value

    # Trang dung nen Pico + design.css -> contrast_ok PASS
    good_dir = tmp_path / "good_pico"
    good_dir.mkdir()
    install_base_assets(good_dir)
    css_text, _ = build_design_css("blue")
    (good_dir / "design.css").write_text(css_text, encoding="utf-8")
    (good_dir / "style.css").write_text("", encoding="utf-8")
    (good_dir / "index.html").write_text(
        '<!DOCTYPE html><html lang="vi"><head><meta charset="UTF-8"><title>Good</title>'
        '<link rel="stylesheet" href="vendor-pico.css">'
        '<link rel="stylesheet" href="theme-base.css">'
        '<link rel="stylesheet" href="design.css">'
        '<link rel="stylesheet" href="style.css">'
        '</head><body><main class="studio-container"><article>'
        '<header><h1>Tieu de</h1></header>'
        '<p>Noi dung ro rang <a href="https://example.com">Lien ket</a></p>'
        '<button type="button">Nut chinh</button>'
        '</article></main></body></html>',
        encoding="utf-8",
    )
    res_good, _, _, _ = run_all_checks(good_dir, spec_text="# Spec\n\n## Mục tiêu\n- Test\n")
    assert res_good["contrast_ok"].passed is True, res_good["contrast_ok"].value


def test_run_studio_end_to_end_pico_integration_mocked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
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

    prompts_seen: list[tuple[str, str]] = []

    def fake_llm(ag, prompt: str, label: str, on_log) -> str:
        prompts_seen.append((label, prompt))
        if label == "PM":
            return (
                "# Spec\n\n"
                "## Mục tiêu\n- Demo Pico\n\n"
                "## Giao diện bắt buộc\n"
                "### Phần tử tĩnh\n- `#main-btn`: nút chính\n"
                "### Phần tử động\n- Không có\n\n"
                "## Kịch bản kiểm thử\n```json\n[]\n```\n\n"
                "## Tính năng\n- Hiển thị\n\n"
                "## Yêu cầu giao diện\n- Gọn\n\n"
                "## Tiêu chí nghiệm thu\n- [ ] Nút chính hoạt động {check: contract_ids_present}\n"
            )
        if label == "Designer":
            return '{"theme": "purple", "accent": null, "lý_do": "Sang tao"}'
        if label == "Dev":
            return (
                "=== FILE: vendor-pico.css ===\n/* hack */\n=== END FILE ===\n"
                "=== FILE: index.html ===\n"
                '<!DOCTYPE html><html lang="vi"><head><meta charset="UTF-8"><title>Demo</title>'
                '<link rel="stylesheet" href="vendor-pico.css">'
                '<link rel="stylesheet" href="theme-base.css">'
                '<link rel="stylesheet" href="design.css">'
                '<link rel="stylesheet" href="style.css">'
                '</head><body><main class="studio-container"><article>'
                '<h1>Demo</h1><button id="main-btn">Bam</button>'
                '</article></main></body></html>\n'
                "=== END FILE ===\n"
                "=== FILE: style.css ===\nmain { margin-top: 1rem; }\n=== END FILE ==="
            )
        return "Khong phat hien loi."

    monkeypatch.setattr(workflow, "_call_direct_llm", fake_llm)

    res = workflow.run_studio("tao trang demo", project_name="pico-e2e")
    assert res.success is True
    assert res.final_status == "PASS"
    assert res.designer_theme is not None and res.designer_theme["theme"] == "purple"
    assert res.llm_request_count == 3  # PM + Designer + Dev (Tester PASS khong goi LLM)
    assert res.screenshot_path and Path(res.screenshot_path).exists()
    assert res.screenshot_mobile_path and Path(res.screenshot_mobile_path).exists()

    proj = Path(res.project_dir)
    # vendor-pico.css khong bi LLM ghi de va khong nam trong prompt
    assert "/* hack */" not in (proj / "vendor-pico.css").read_text(encoding="utf-8")
    assert "#6d28d9" in (proj / "design.css").read_text(encoding="utf-8")
    for _, pr in prompts_seen:
        assert "Pico v2" not in pr and "pico.min.css" not in pr and "rgba(0,0,0,0)" not in pr
        assert len(pr) < 6000  # khong nhet 83KB vendor-pico.css vao prompt
