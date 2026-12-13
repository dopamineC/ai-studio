from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from checks import contrast_ratio_rgb

BASE_DIR = Path(__file__).resolve().parent
THEME_BASE_CSS_PATH = BASE_DIR / "assets" / "theme_base.css"

VALID_THEMES = ("blue", "green", "purple", "orange")

THEME_PALETTES: dict[str, dict[str, dict[str, str]]] = {
    "blue": {
        "light": {
            "--pico-background-color": "#f8fafc",
            "--pico-card-background-color": "#ffffff",
            "--pico-color": "#0f172a",
            "--pico-muted-color": "#475569",
            "--pico-primary": "#1d4ed8",
            "--pico-primary-background": "#1d4ed8",
            "--pico-primary-hover": "#1e40af",
            "--pico-primary-hover-background": "#1e40af",
            "--pico-primary-inverse": "#ffffff",
            "--pico-border-radius": "0.5rem",
        },
        "dark": {
            "--pico-background-color": "#0b1120",
            "--pico-card-background-color": "#111827",
            "--pico-color": "#f1f5f9",
            "--pico-muted-color": "#94a3b8",
            "--pico-primary": "#60a5fa",
            "--pico-primary-background": "#2563eb",
            "--pico-primary-hover": "#93c5fd",
            "--pico-primary-hover-background": "#1d4ed8",
            "--pico-primary-inverse": "#ffffff",
            "--pico-border-radius": "0.5rem",
        },
    },
    "green": {
        "light": {
            "--pico-background-color": "#f6fbf8",
            "--pico-card-background-color": "#ffffff",
            "--pico-color": "#0f2419",
            "--pico-muted-color": "#425b4c",
            "--pico-primary": "#15803d",
            "--pico-primary-background": "#15803d",
            "--pico-primary-hover": "#166534",
            "--pico-primary-hover-background": "#166534",
            "--pico-primary-inverse": "#ffffff",
            "--pico-border-radius": "0.5rem",
        },
        "dark": {
            "--pico-background-color": "#07170f",
            "--pico-card-background-color": "#0f2419",
            "--pico-color": "#ecfdf5",
            "--pico-muted-color": "#94b8a6",
            "--pico-primary": "#4ade80",
            "--pico-primary-background": "#166534",
            "--pico-primary-hover": "#86efac",
            "--pico-primary-hover-background": "#15803d",
            "--pico-primary-inverse": "#ffffff",
            "--pico-border-radius": "0.5rem",
        },
    },
    "purple": {
        "light": {
            "--pico-background-color": "#faf7ff",
            "--pico-card-background-color": "#ffffff",
            "--pico-color": "#1e1338",
            "--pico-muted-color": "#5b4b7a",
            "--pico-primary": "#6d28d9",
            "--pico-primary-background": "#6d28d9",
            "--pico-primary-hover": "#5b21b6",
            "--pico-primary-hover-background": "#5b21b6",
            "--pico-primary-inverse": "#ffffff",
            "--pico-border-radius": "0.75rem",
        },
        "dark": {
            "--pico-background-color": "#120b24",
            "--pico-card-background-color": "#1b1233",
            "--pico-color": "#f5f3ff",
            "--pico-muted-color": "#b4a7d6",
            "--pico-primary": "#c084fc",
            "--pico-primary-background": "#6d28d9",
            "--pico-primary-hover": "#d8b4fe",
            "--pico-primary-hover-background": "#5b21b6",
            "--pico-primary-inverse": "#ffffff",
            "--pico-border-radius": "0.75rem",
        },
    },
    "orange": {
        "light": {
            "--pico-background-color": "#fffaf5",
            "--pico-card-background-color": "#ffffff",
            "--pico-color": "#271509",
            "--pico-muted-color": "#6b4c35",
            "--pico-primary": "#c2410c",
            "--pico-primary-background": "#c2410c",
            "--pico-primary-hover": "#9a3412",
            "--pico-primary-hover-background": "#9a3412",
            "--pico-primary-inverse": "#ffffff",
            "--pico-border-radius": "0.625rem",
        },
        "dark": {
            "--pico-background-color": "#1c1109",
            "--pico-card-background-color": "#29190d",
            "--pico-color": "#fff7ed",
            "--pico-muted-color": "#d6b398",
            "--pico-primary": "#fb923c",
            "--pico-primary-background": "#c2410c",
            "--pico-primary-hover": "#fdba74",
            "--pico-primary-hover-background": "#9a3412",
            "--pico-primary-inverse": "#ffffff",
            "--pico-border-radius": "0.625rem",
        },
    },
}


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _rgb_to_hex(rgb: tuple[int, int, int]) -> str:
    return "#{:02x}{:02x}{:02x}".format(
        max(0, min(255, rgb[0])),
        max(0, min(255, rgb[1])),
        max(0, min(255, rgb[2])),
    )


def _mix_rgb(c1: tuple[int, int, int], c2: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return (
        round(c1[0] + (c2[0] - c1[0]) * t),
        round(c1[1] + (c2[1] - c1[1]) * t),
        round(c1[2] + (c2[2] - c1[2]) * t),
    )


def parse_designer_json(raw_text: str) -> tuple[str, str | None, str, list[str]]:
    """Parse JSON đầu ra của Designer; fallback về 'blue' nếu JSON sai hoặc theme lạ."""
    warnings: list[str] = []
    cleaned = (raw_text or "").strip()
    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned, re.IGNORECASE)
    if fence_match:
        cleaned = fence_match.group(1).strip()
    elif "{" in cleaned and "}" in cleaned:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        cleaned = cleaned[start : end + 1]

    try:
        data: Any = json.loads(cleaned)
    except Exception:
        warnings.append("Designer tra ve JSON khong hop le; dung chu de mac dinh 'blue'.")
        return "blue", None, "Mac dinh do JSON khong hop le.", warnings

    if not isinstance(data, dict):
        warnings.append("Designer JSON khong phai object; dung chu de mac dinh 'blue'.")
        return "blue", None, "Mac dinh do JSON khong hop le.", warnings

    raw_theme = str(data.get("theme", "")).strip().lower()
    if raw_theme not in VALID_THEMES:
        warnings.append(f"Chu de '{raw_theme}' khong nam trong danh sach cho phep; dung 'blue'.")
        theme = "blue"
    else:
        theme = raw_theme

    raw_accent = data.get("accent")
    accent: str | None = None
    if raw_accent is not None and str(raw_accent).strip().lower() not in ("", "null", "none"):
        cand = str(raw_accent).strip()
        if re.fullmatch(r"#[0-9a-fA-F]{6}", cand):
            accent = cand.lower()
        else:
            warnings.append(f"Ma mau accent '{cand}' khong dung dinh dang #RRGGBB; bo qua accent.")

    reason = str(data.get("lý_do") or data.get("ly_do") or data.get("reason") or "").strip()
    return theme, accent, reason, warnings


def _apply_accent_if_accessible(
    light_vars: dict[str, str],
    dark_vars: dict[str, str],
    accent: str,
) -> tuple[bool, str | None]:
    """Kiểm tra và áp dụng accent nếu đạt tương phản >= 4.5 cho cả sáng và tối."""
    acc_rgb = _hex_to_rgb(accent)
    light_bg = _hex_to_rgb(light_vars["--pico-background-color"])
    light_card = _hex_to_rgb(light_vars["--pico-card-background-color"])
    dark_bg = _hex_to_rgb(dark_vars["--pico-background-color"])
    dark_card = _hex_to_rgb(dark_vars["--pico-card-background-color"])

    white = (255, 255, 255)
    dark_ink = (15, 23, 42)
    inv_rgb = white if contrast_ratio_rgb(white, acc_rgb) >= contrast_ratio_rgb(dark_ink, acc_rgb) else dark_ink
    inv_hex = _rgb_to_hex(inv_rgb)

    if contrast_ratio_rgb(inv_rgb, acc_rgb) < 4.5:
        return False, f"Mau accent {accent} khong dat tuong phan chu/nen nut >= 4.5; dung mau chu de."

    if contrast_ratio_rgb(acc_rgb, light_bg) < 4.5 or contrast_ratio_rgb(acc_rgb, light_card) < 4.5:
        return False, f"Mau accent {accent} khong dat tuong phan >= 4.5 tren nen sang; dung mau chu de."

    # Trong che do toi, dung accent lam nen nut (da dat inv/acc >= 4.5), va tim mau link sang hon neu can
    dark_link_rgb = acc_rgb
    if contrast_ratio_rgb(dark_link_rgb, dark_bg) < 4.5 or contrast_ratio_rgb(dark_link_rgb, dark_card) < 4.5:
        # Thu lam sang accent len de dat >= 4.5 tren nen toi
        found = None
        for step in (0.35, 0.5, 0.65, 0.8):
            cand = _mix_rgb(acc_rgb, white, step)
            if contrast_ratio_rgb(cand, dark_bg) >= 4.5 and contrast_ratio_rgb(cand, dark_card) >= 4.5:
                found = cand
                break
        if found is None:
            return False, f"Mau accent {accent} khong dat tuong phan >= 4.5 tren nen toi; dung mau chu de."
        dark_link_rgb = found

    light_hover = _rgb_to_hex(_mix_rgb(acc_rgb, (0, 0, 0), 0.16))
    dark_link_hover = _rgb_to_hex(_mix_rgb(dark_link_rgb, white, 0.25))

    light_vars["--pico-primary"] = accent
    light_vars["--pico-primary-background"] = accent
    light_vars["--pico-primary-hover"] = light_hover
    light_vars["--pico-primary-hover-background"] = light_hover
    light_vars["--pico-primary-inverse"] = inv_hex
    light_vars["--pico-primary-focus"] = f"rgba({acc_rgb[0]}, {acc_rgb[1]}, {acc_rgb[2]}, 0.25)"

    dark_vars["--pico-primary"] = _rgb_to_hex(dark_link_rgb)
    dark_vars["--pico-primary-background"] = accent
    dark_vars["--pico-primary-hover"] = dark_link_hover
    dark_vars["--pico-primary-hover-background"] = light_hover
    dark_vars["--pico-primary-inverse"] = inv_hex
    dark_vars["--pico-primary-focus"] = f"rgba({dark_link_rgb[0]}, {dark_link_rgb[1]}, {dark_link_rgb[2]}, 0.35)"
    return True, None


def build_design_css(theme: str, accent: str | None = None) -> tuple[str, list[str]]:
    """Sinh nội dung design.css từ chủ đề đã kiểm chứng và accent (nếu đạt tương phản)."""
    warnings: list[str] = []
    chosen = theme if theme in THEME_PALETTES else "blue"
    light_vars = dict(THEME_PALETTES[chosen]["light"])
    dark_vars = dict(THEME_PALETTES[chosen]["dark"])

    if accent:
        ok, warn = _apply_accent_if_accessible(light_vars, dark_vars, accent)
        if not ok and warn:
            warnings.append(warn)

    light_body = "\n".join(f"  {k}: {v};" for k, v in light_vars.items())
    dark_body = "\n".join(f"  {k}: {v};" for k, v in dark_vars.items())

    css = (
        f"/* Chu de: {chosen} (sinh tu dong, dat tuong phan WCAG >= 4.5) */\n"
        f':root:not([data-theme="dark"]),\n'
        f'[data-theme="light"] {{\n'
        f"{light_body}\n"
        f"}}\n\n"
        f':root[data-theme="dark"],\n'
        f'[data-theme="dark"] {{\n'
        f"{dark_body}\n"
        f"}}\n\n"
        f"@media only screen and (prefers-color-scheme: dark) {{\n"
        f'  :root:not([data-theme="light"]) {{\n'
        + "\n".join(f"    {k}: {v};" for k, v in dark_vars.items())
        + "\n  }\n}\n"
    )
    return css, warnings


def extract_theme_base_classes() -> list[str]:
    """Đọc động danh sách class tiện dụng từ assets/theme_base.css."""
    if not THEME_BASE_CSS_PATH.exists():
        return []
    text = THEME_BASE_CSS_PATH.read_text(encoding="utf-8")
    # Chỉ lấy tên class nằm ở phần selector (trước dấu {)
    selectors_part = re.sub(r"\{[^}]*\}", " ", text)
    found: list[str] = []
    for m in re.finditer(r"\.([a-zA-Z][a-zA-Z0-9_-]*)", selectors_part):
        cls = f".{m.group(1)}"
        if cls not in found:
            found.append(cls)
    return found
