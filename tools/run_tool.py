"""Tool chay file Python va kiem tra HTML/CSS an toan tren Windows."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Type

from bs4 import BeautifulSoup
from crewai.tools import BaseTool
from pydantic import BaseModel, Field

from tools.file_tool import PathSecurityError, resolve_safe_path

MAX_OUTPUT_CHARS = 4000
DEFAULT_TIMEOUT_SECONDS = 10

_CSS_URL_RE = re.compile(r"url\(\s*(['\"]?)(.*?)\1\s*\)", re.IGNORECASE)
_CSS_IMPORT_RE = re.compile(r"@import\s+(?:url\(\s*)?['\"]([^'\"]+)['\"]", re.IGNORECASE)


def _build_sanitized_env() -> dict[str, str]:
    """Tao moi truong toi thieu cho subprocess, loai bo hoan toan API key va bien nhay cam."""
    safe_keys = ("PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP", "PATHEXT")
    env = {k: os.environ[k] for k in safe_keys if k in os.environ}
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _truncate(text: str, limit: int = MAX_OUTPUT_CHARS) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n... [Da cat bot, tong {len(text)} ky tu]"


def _is_external_url(url: str) -> bool:
    lower = url.strip().lower()
    return lower.startswith(("http://", "https://", "//"))


def check_css_balanced(css_text: str) -> bool:
    """Kiem tra dau ngoac nhon {} va chuoi trong CSS co can bang hay khong."""
    depth = 0
    in_str: str | None = None
    in_comment = False
    escaped = False
    i = 0
    n = len(css_text)

    while i < n:
        ch = css_text[i]
        nxt = css_text[i + 1] if i + 1 < n else ""
        if in_comment:
            if ch == "*" and nxt == "/":
                in_comment = False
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
        if ch == "/" and nxt == "*":
            in_comment = True
            i += 2
            continue
        if ch in ('"', "'"):
            in_str = ch
            i += 1
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0:
                return False
        i += 1

    return depth == 0 and in_str is None and not in_comment


def _extract_css_refs(css_text: str) -> list[str]:
    """Trich xuat cac URL trong url(...) va @import cua CSS."""
    refs: list[str] = []
    for _, url in _CSS_URL_RE.findall(css_text):
        if url.strip():
            refs.append(url.strip())
    for url in _CSS_IMPORT_RE.findall(css_text):
        if url.strip():
            refs.append(url.strip())
    return refs


def run_python_file(
    project_dir: Path,
    rel_path: str,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
) -> str:
    """Chay mot file Python trong project_dir voi timeout va moi truong sach."""
    try:
        target = resolve_safe_path(project_dir, rel_path)
    except PathSecurityError as exc:
        return f"[LOI BAO MAT] {exc}"

    if not target.exists() or not target.is_file():
        return f"[LOI] Khong tim thay file: '{rel_path}'"

    if target.suffix.lower() != ".py":
        return "[LOI] Chi cho phep chay file .py"

    project_resolved = project_dir.resolve()
    try:
        proc = subprocess.run(
            [sys.executable, str(target)],
            cwd=str(project_resolved),
            env=_build_sanitized_env(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            shell=False,
        )
    except subprocess.TimeoutExpired:
        return f"[TIMEOUT] File '{rel_path}' chay qua {timeout} giay va da bi dung."
    except Exception as exc:
        return f"[LOI CHAY PYTHON] {exc}"

    stdout = _truncate(proc.stdout.strip())
    stderr = _truncate(proc.stderr.strip())
    return (
        f"Exit code: {proc.returncode}\n"
        f"--- STDOUT ---\n{stdout or '(trong)'}\n"
        f"--- STDERR ---\n{stderr or '(trong)'}"
    )


def check_html_file(project_dir: Path, rel_path: str) -> str:
    """Kiem tra HTML, phan biet tai nguyen tai ve (http/https -> LOI) va <a href> ngoai (chi canh bao nhe)."""
    try:
        target = resolve_safe_path(project_dir, rel_path)
    except PathSecurityError as exc:
        return f"[LOI BAO MAT] {exc}"

    if not target.exists() or not target.is_file():
        return f"[LOI] Khong tim thay file HTML: '{rel_path}'"

    html_text = target.read_text(encoding="utf-8", errors="replace")
    if not html_text.strip():
        return f"[LOI] File '{rel_path}' dang rong."

    soup = BeautifulSoup(html_text, "html.parser")
    errors: list[str] = []
    warnings: list[str] = []

    if soup.find("html") is None:
        errors.append("Thieu the <html>.")
    if soup.find("body") is None:
        errors.append("Thieu the <body>.")

    html_parent = target.parent
    project_resolved = project_dir.resolve()

    def _check_asset_ref(ref: str, source_label: str) -> None:
        val = ref.strip()
        if not val or val.lower().startswith(("data:", "mailto:", "tel:", "javascript:", "#")):
            return
        if _is_external_url(val):
            errors.append(f"Tai nguyen ngoai, khong dung duoc offline ({source_label}): '{val}'")
            return
        clean_ref = val.split("?", 1)[0].split("#", 1)[0]
        if not clean_ref:
            return
        try:
            rel_to_project = (html_parent / clean_ref).relative_to(project_resolved).as_posix()
            ref_path = resolve_safe_path(project_resolved, rel_to_project)
            if not ref_path.exists():
                errors.append(f"Thieu tai nguyen cuc bo ({source_label}): '{val}'")
        except Exception:
            errors.append(f"Lien ket tai nguyen khong hop le hoac vuot pham vi du an ({source_label}): '{val}'")

    # 1. Tai nguyen can tai ve: img, script, link, iframe, source, video, audio
    asset_specs = [
        ("img", "src"),
        ("script", "src"),
        ("link", "href"),
        ("iframe", "src"),
        ("source", "src"),
        ("video", "src"),
        ("audio", "src"),
    ]
    checked_css_files: list[Path] = []
    for tag_name, attr in asset_specs:
        for tag in soup.find_all(tag_name):
            val = tag.get(attr)
            if isinstance(val, str) and val.strip():
                _check_asset_ref(val, f"<{tag_name} {attr}>")
                if tag_name == "link" and not _is_external_url(val):
                    clean = val.split("?", 1)[0].split("#", 1)[0]
                    if clean.endswith(".css"):
                        try:
                            p = resolve_safe_path(
                                project_resolved,
                                (html_parent / clean).relative_to(project_resolved).as_posix(),
                            )
                            if p.exists():
                                checked_css_files.append(p)
                        except Exception:
                            pass

    # 2. CSS url(...) va @import trong <style> va cac file CSS cuc bo
    for style_tag in soup.find_all("style"):
        css_inline = style_tag.string or style_tag.get_text() or ""
        for ref in _extract_css_refs(css_inline):
            _check_asset_ref(ref, "<style> CSS")
    for css_path in checked_css_files:
        css_content = css_path.read_text(encoding="utf-8", errors="replace")
        for ref in _extract_css_refs(css_content):
            _check_asset_ref(ref, f"CSS {css_path.name}")

    # 3. Lien ket dieu huong <a href>: chi canh bao nhe neu la URL ngoai, KHONG bao loi
    for a_tag in soup.find_all("a"):
        href = a_tag.get("href")
        if isinstance(href, str) and _is_external_url(href):
            warnings.append(f"Lien ket dieu huong ngoai (<a href>): '{href.strip()}' (chi canh bao nhe)")

    if errors:
        lines = ["[LOI HTML]"] + [f"- {e}" for e in errors]
        if warnings:
            lines.extend(f"- [Canh bao nhe] {w}" for w in warnings)
        return "\n".join(lines)

    base_ok = f"[OK] File '{rel_path}' hop le ({len(html_text)} ky tu, khong co loi tai nguyen/cau truc)."
    if warnings:
        return base_ok + "\n" + "\n".join(f"- [Canh bao nhe] {w}" for w in warnings)
    return base_ok


class _RunPythonInput(BaseModel):
    path: str = Field(..., description="Duong dan tuong doi toi file .py trong du an")
    timeout: int = Field(default=DEFAULT_TIMEOUT_SECONDS, ge=1, le=30, description="Timeout tinh bang giay (1-30)")


class _CheckHtmlInput(BaseModel):
    path: str = Field(..., description="Duong dan tuong doi toi file .html trong du an, vi du: index.html")


class RunPythonTool(BaseTool):
    name: str = "run_python_file"
    description: str = "Chay file Python trong thu muc du an voi timeout va moi truong an toan."
    args_schema: Type[BaseModel] = _RunPythonInput
    project_dir: Path

    def _run(self, path: str, timeout: int = DEFAULT_TIMEOUT_SECONDS) -> str:
        return run_python_file(self.project_dir, path, timeout=timeout)


class CheckHtmlTool(BaseTool):
    name: str = "check_html_file"
    description: str = "Kiem tra cau truc HTML, tai nguyen ngoai va lien ket cuc bo."
    args_schema: Type[BaseModel] = _CheckHtmlInput
    project_dir: Path

    def _run(self, path: str) -> str:
        return check_html_file(self.project_dir, path)


def create_run_tools(project_dir: Path) -> list[BaseTool]:
    """Tao bo tool chay code va kiem tra HTML gan chat vao project_dir."""
    resolved = project_dir.resolve()
    return [
        RunPythonTool(project_dir=resolved),
        CheckHtmlTool(project_dir=resolved),
    ]
