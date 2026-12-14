"""Kho câu thoại tiếng Việt theo cặp vai trò & bối cảnh cho Văn phòng Pixel 2D."""

from __future__ import annotations

import json
import random
import re
from pathlib import Path
from typing import Any

CHATTER_PATH = Path(__file__).resolve().parent / "chatter.json"
MAX_CHATTER_LEN = 40
ALLOWED_PLACEHOLDERS = {"fix_round", "requests"}
_PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z0-9_]+)\}")
_SECRET_LIKE_RE = re.compile(r"(gsk_[A-Za-z0-9]{10,}|AIza[0-9A-Za-z_\-]{10,}|sk-[A-Za-z0-9]{10,}|AQ\.[A-Za-z0-9_\-]{10,})")

REQUIRED_CONTEXTS = (
    "startup",
    "idle_general",
    "after_pass_r1",
    "after_fix_pass",
    "after_quota_error",
    "after_request_limit",
)
REQUIRED_PAIRS = (
    "pm_designer",
    "pm_dev",
    "pm_tester",
    "designer_dev",
    "designer_tester",
    "dev_tester",
)


def format_chatter_line(template: str, *, fix_round: int = 0, requests: int = 0) -> str:
    """Điền các chỗ trống an toàn ({fix_round}, {requests}) và cắt theo ranh giới từ <= 40 ký tự."""
    text = str(template or "").strip()
    text = text.replace("{fix_round}", str(int(fix_round))).replace("{requests}", str(int(requests)))
    if len(text) > MAX_CHATTER_LEN:
        cut = text[: MAX_CHATTER_LEN - 1]
        if " " in cut:
            cut = cut.rsplit(" ", 1)[0]
        text = cut.rstrip(" ,.;:") + "…"
    return text


def validate_chatter_bank(bank: dict[str, Any]) -> dict[str, Any]:
    """Kiểm tra cấu trúc kho câu mẫu: đủ nhóm (>=8 câu), độ dài <=40, không biến lạ/key."""
    if not isinstance(bank, dict):
        raise ValueError("chatter.json phải là JSON object")
    contexts = bank.get("contexts")
    pairs = bank.get("pairs")
    if not isinstance(contexts, dict) or not isinstance(pairs, dict):
        raise ValueError("chatter.json thiếu mục 'contexts' hoặc 'pairs'")

    for ctx in REQUIRED_CONTEXTS:
        lines = contexts.get(ctx)
        if not isinstance(lines, list) or len(lines) < 8:
            raise ValueError(f"Nhóm context '{ctx}' phải có ít nhất 8 câu")
    for pair in REQUIRED_PAIRS:
        lines = pairs.get(pair)
        if not isinstance(lines, list) or len(lines) < 8:
            raise ValueError(f"Nhóm pair '{pair}' phải có ít nhất 8 câu")

    for group_name, group_dict in (("contexts", contexts), ("pairs", pairs)):
        for key, lines in group_dict.items():
            if not isinstance(lines, list):
                raise ValueError(f"{group_name}.{key} phải là danh sách")
            for idx, line in enumerate(lines):
                if not isinstance(line, str) or not line.strip():
                    raise ValueError(f"{group_name}.{key}[{idx}] rỗng")
                if _SECRET_LIKE_RE.search(line):
                    raise ValueError(f"{group_name}.{key}[{idx}] chứa chuỗi giống API key")
                placeholders = set(_PLACEHOLDER_RE.findall(line))
                unknown = placeholders - ALLOWED_PLACEHOLDERS
                if unknown:
                    raise ValueError(f"{group_name}.{key}[{idx}] chứa biến lạ: {sorted(unknown)}")
                rendered = format_chatter_line(line, fix_round=9, requests=99)
                if len(rendered) > MAX_CHATTER_LEN:
                    raise ValueError(
                        f"{group_name}.{key}[{idx}] dài {len(rendered)} > {MAX_CHATTER_LEN}: {rendered!r}"
                    )
    return bank


def load_chatter_bank(path: Path | None = None) -> dict[str, Any]:
    """Đọc và kiểm chứng kho câu mẫu từ pixel_office/chatter.json."""
    target = path or CHATTER_PATH
    data = json.loads(target.read_text(encoding="utf-8"))
    return validate_chatter_bank(data)


def canonical_pair_key(role_a: str, role_b: str) -> str:
    """Chuẩn hóa khóa cặp vai trò theo thứ tự PM -> Designer -> Dev -> Tester."""
    order = {"pm": 0, "designer": 1, "dev": 2, "tester": 3}
    a = role_a.lower()
    b = role_b.lower()
    if order.get(a, 99) > order.get(b, 99):
        a, b = b, a
    return f"{a}_{b}"


def generate_chatter_exchange(
    role_a: str,
    role_b: str,
    *,
    context: str = "idle_general",
    fix_round: int = 0,
    requests: int = 0,
    turns: int = 3,
    rng: random.Random | None = None,
    bank: dict[str, Any] | None = None,
) -> list[tuple[str, str]]:
    """Sinh 2-4 câu thoại luân phiên theo cặp vai trò và bối cảnh."""
    data = bank or load_chatter_bank()
    r = rng or random.Random()
    pair_key = canonical_pair_key(role_a, role_b)
    ctx_pool = list(data["contexts"].get(context) or data["contexts"]["idle_general"])
    pair_pool = list(data["pairs"].get(pair_key) or [])
    combined = ctx_pool + pair_pool
    n_turns = max(2, min(4, int(turns)))
    out: list[tuple[str, str]] = []
    used: set[str] = set()
    for i in range(n_turns):
        speaker = role_a if i % 2 == 0 else role_b
        candidates = [c for c in (pair_pool if i % 2 == 1 and pair_pool else combined) if c not in used] or combined
        tpl = r.choice(candidates)
        used.add(tpl)
        out.append((speaker, format_chatter_line(tpl, fix_round=fix_round, requests=requests)))
    return out
