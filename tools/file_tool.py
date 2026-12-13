"""Tool thao tac file an toan, chi cho phep doc/ghi ben trong output/<project>/."""

from __future__ import annotations

import re
from pathlib import Path, PureWindowsPath
from typing import Type

from crewai.tools import BaseTool
from pydantic import BaseModel, Field

MAX_FILE_SIZE_BYTES = 500 * 1024  # 500 KB
MAX_FILES_PER_PROJECT = 50

_WINDOWS_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
    "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
}
_INVALID_WIN_CHARS_RE = re.compile(r'[<>:"|?*]')


class PathSecurityError(ValueError):
    """Loi vi pham bao mat duong dan hoac gioi han luu tru."""


def _validate_segment(segment: str) -> None:
    """Kiem tra tung thanh phan ten thu muc/file theo quy tac an toan tren Windows."""
    if not segment or segment in {".", ".."}:
        raise PathSecurityError(f"Thanh phan duong dan khong hop le: '{segment}'")

    if segment.endswith(".") or segment.endswith(" "):
        raise PathSecurityError(
            f"Ten file/thu muc khong duoc ket thuc bang dau cham hoac khoang trang: '{segment}'"
        )

    if _INVALID_WIN_CHARS_RE.search(segment):
        raise PathSecurityError(f"Ten file chua ky tu cam tren Windows: '{segment}'")

    stem = segment.split(".", 1)[0].upper()
    if stem in _WINDOWS_RESERVED_NAMES:
        raise PathSecurityError(f"Ten file trung thiet bi he thong Windows: '{segment}'")


def resolve_safe_path(base_dir: Path, rel_path: str) -> Path:
    """Chuyen duong dan tuong doi thanh duong dan tuyet doi an toan ben trong base_dir."""
    if not isinstance(rel_path, str) or not rel_path.strip():
        raise PathSecurityError("Duong dan khong duoc de trong.")

    if "\x00" in rel_path:
        raise PathSecurityError("Duong dan chua ky tu null.")

    if rel_path != rel_path.strip():
        raise PathSecurityError(f"Duong dan khong duoc co khoang trang dau/cuoi: '{rel_path}'")

    cleaned = rel_path

    # Chan duong dan UNC (\\server\share hoac //server/share) va duong dan bat dau bang / hoac \
    if cleaned.startswith(("/", "\\")):
        raise PathSecurityError(f"Khong cho phep duong dan tuyet doi hoac UNC: '{rel_path}'")

    # Chan o dia Windows (C:\..., D:file.txt)
    if re.match(r"^[A-Za-z]:", cleaned):
        raise PathSecurityError(f"Khong cho phep chi dinh o dia: '{rel_path}'")

    win_path = PureWindowsPath(cleaned)
    if win_path.is_absolute() or win_path.drive or win_path.root:
        raise PathSecurityError(f"Khong cho phep duong dan tuyet doi: '{rel_path}'")

    for part in win_path.parts:
        _validate_segment(part)

    base_resolved = base_dir.resolve()
    candidate = base_resolved.joinpath(*win_path.parts)

    # Kiem tra symlink tren tung cap thu muc cha va dich
    current = base_resolved
    for part in win_path.parts:
        current = current / part
        if current.exists() and current.is_symlink():
            raise PathSecurityError(f"Khong cho phep thao tac qua symlink: '{rel_path}'")

    resolved = candidate.resolve()
    if not resolved.is_relative_to(base_resolved):
        raise PathSecurityError(f"Duong dan vuot ra ngoai thu muc du an: '{rel_path}'")

    return resolved


def safe_write_file(project_dir: Path, rel_path: str, content: str) -> str:
    """Ghi noi dung UTF-8 vao file an toan trong project_dir."""
    target = resolve_safe_path(project_dir, rel_path)
    data = content.encode("utf-8")

    if len(data) > MAX_FILE_SIZE_BYTES:
        raise PathSecurityError(
            f"Kich thuoc file vuot gioi han {MAX_FILE_SIZE_BYTES // 1024}KB "
            f"(hien tai: {len(data) // 1024}KB)."
        )

    project_resolved = project_dir.resolve()
    project_resolved.mkdir(parents=True, exist_ok=True)

    # Kiem tra gioi han so file neu tao file moi
    if not target.exists():
        existing_count = sum(1 for p in project_resolved.rglob("*") if p.is_file())
        if existing_count >= MAX_FILES_PER_PROJECT:
            raise PathSecurityError(
                f"Vuot gioi han toi da {MAX_FILES_PER_PROJECT} file moi du an."
            )

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    rel_display = target.relative_to(project_resolved).as_posix()
    return f"Da ghi thanh cong: {rel_display} ({len(data)} bytes)"


def safe_read_file(project_dir: Path, rel_path: str, max_chars: int = 20000) -> str:
    """Doc noi dung file an toan trong project_dir."""
    target = resolve_safe_path(project_dir, rel_path)
    if not target.exists() or not target.is_file():
        raise FileNotFoundError(f"Khong tim thay file: '{rel_path}'")

    text = target.read_text(encoding="utf-8", errors="replace")
    if len(text) > max_chars:
        return text[:max_chars] + f"\n... [Da cat bot, tong {len(text)} ky tu]"
    return text


def safe_list_files(project_dir: Path) -> str:
    """Liet ke tat ca file trong project_dir."""
    project_resolved = project_dir.resolve()
    if not project_resolved.exists():
        return "(Thu muc du an chua co file nao)"

    files = sorted(p for p in project_resolved.rglob("*") if p.is_file() and not p.is_symlink())
    if not files:
        return "(Thu muc du an dang rong)"

    lines = [
        f"- {p.relative_to(project_resolved).as_posix()} ({p.stat().st_size} bytes)"
        for p in files
    ]
    return "\n".join(lines)


class _WriteFileInput(BaseModel):
    path: str = Field(..., description="Duong dan tuong doi trong du an, vi du: index.html hoac css/style.css")
    content: str = Field(..., description="Noi dung van ban UTF-8 can ghi vao file")


class _ReadFileInput(BaseModel):
    path: str = Field(..., description="Duong dan tuong doi cua file can doc, vi du: spec.md")


class _EmptyInput(BaseModel):
    pass


class WriteProjectFileTool(BaseTool):
    name: str = "write_project_file"
    description: str = "Ghi noi dung vao mot file ben trong thu muc du an (chi dung duong dan tuong doi)."
    args_schema: Type[BaseModel] = _WriteFileInput
    project_dir: Path

    def _run(self, path: str, content: str) -> str:
        try:
            return safe_write_file(self.project_dir, path, content)
        except Exception as exc:
            return f"[LOI GHI FILE] {exc}"


class ReadProjectFileTool(BaseTool):
    name: str = "read_project_file"
    description: str = "Doc noi dung mot file ben trong thu muc du an."
    args_schema: Type[BaseModel] = _ReadFileInput
    project_dir: Path

    def _run(self, path: str) -> str:
        try:
            return safe_read_file(self.project_dir, path)
        except Exception as exc:
            return f"[LOI DOC FILE] {exc}"


class ListProjectFilesTool(BaseTool):
    name: str = "list_project_files"
    description: str = "Liet ke danh sach tat ca file hien co trong thu muc du an."
    args_schema: Type[BaseModel] = _EmptyInput
    project_dir: Path

    def _run(self) -> str:
        try:
            return safe_list_files(self.project_dir)
        except Exception as exc:
            return f"[LOI LIET KE FILE] {exc}"


def create_file_tools(project_dir: Path) -> list[BaseTool]:
    """Tao bo tool doc/ghi/liet ke file gan chat vao thu muc project_dir."""
    resolved = project_dir.resolve()
    return [
        WriteProjectFileTool(project_dir=resolved),
        ReadProjectFileTool(project_dir=resolved),
        ListProjectFilesTool(project_dir=resolved),
    ]
