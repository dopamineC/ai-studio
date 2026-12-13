"""Unit tests bao mat va chuc nang cho tools/file_tool.py va tools/run_tool.py."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from tools.file_tool import (
    MAX_FILES_PER_PROJECT,
    MAX_FILE_SIZE_BYTES,
    PathSecurityError,
    resolve_safe_path,
    safe_list_files,
    safe_read_file,
    safe_write_file,
)
from tools.run_tool import check_html_file, run_python_file


@pytest.fixture
def project_dir(tmp_path: Path) -> Path:
    proj = tmp_path / "output" / "demo_project"
    proj.mkdir(parents=True)
    return proj


@pytest.mark.parametrize(
    "bad_path",
    [
        "",
        "   ",
        "../outside.txt",
        "sub/../../outside.txt",
        "..\\outside.txt",
        "/etc/passwd",
        "\\Windows\\System32\\drivers\\etc\\hosts",
        "C:\\temp\\evil.txt",
        "D:evil.txt",
        "\\\\server\\share\\evil.txt",
        "//server/share/evil.txt",
        "CON",
        "NUL",
        "nul.txt",
        "COM1",
        "LPT1.html",
        "file.",
        "file ",
        "dir./index.html",
        "dir /index.html",
        "bad<name>.txt",
        "bad|name.txt",
        "bad\x00name.txt",
    ],
)
def test_file_tool_blocks_unsafe_paths(project_dir: Path, bad_path: str) -> None:
    with pytest.raises(PathSecurityError):
        resolve_safe_path(project_dir, bad_path)

    with pytest.raises(PathSecurityError):
        safe_write_file(project_dir, bad_path, "hacked")


def test_file_tool_blocks_symlink_escape(
    project_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    outside = tmp_path / "secret.txt"
    outside.write_text("secret", encoding="utf-8")
    link_path = project_dir / "link.txt"

    try:
        link_path.symlink_to(outside)
    except OSError:
        # Fallback: gia lap symlink neu Windows khong cap quyen SeCreateSymbolicLinkPrivilege
        link_path.write_text("dummy", encoding="utf-8")
        orig_is_symlink = Path.is_symlink

        def fake_is_symlink(self: Path) -> bool:
            if self.name == "link.txt":
                return True
            return orig_is_symlink(self)

        monkeypatch.setattr(Path, "is_symlink", fake_is_symlink)

    with pytest.raises(PathSecurityError):
        safe_read_file(project_dir, "link.txt")

    with pytest.raises(PathSecurityError):
        safe_write_file(project_dir, "link.txt", "overwrite")


def test_file_tool_size_and_count_limits(project_dir: Path) -> None:
    oversized = "a" * (MAX_FILE_SIZE_BYTES + 1)
    with pytest.raises(PathSecurityError):
        safe_write_file(project_dir, "big.txt", oversized)

    for i in range(MAX_FILES_PER_PROJECT):
        safe_write_file(project_dir, f"f_{i}.txt", "ok")

    with pytest.raises(PathSecurityError):
        safe_write_file(project_dir, "overflow.txt", "too many")


def test_file_tool_valid_rw_and_list(project_dir: Path) -> None:
    msg = safe_write_file(project_dir, "css/style.css", "body { color: #111; }")
    assert "Da ghi thanh cong" in msg
    assert safe_read_file(project_dir, "css/style.css") == "body { color: #111; }"
    listing = safe_list_files(project_dir)
    assert "css/style.css" in listing


def test_run_python_cwd_and_sanitized_env(project_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_API_KEY", "super_secret_key_123")
    monkeypatch.setenv("GEMINI_API_KEY", "super_secret_gemini_456")

    safe_write_file(
        project_dir,
        "check_env.py",
        (
            "import os\n"
            "print('CWD=' + os.getcwd())\n"
            "print('HAS_LLM_KEY=' + str('LLM_API_KEY' in os.environ))\n"
            "print('HAS_GEMINI_KEY=' + str('GEMINI_API_KEY' in os.environ))\n"
        ),
    )

    out = run_python_file(project_dir, "check_env.py", timeout=5)
    assert "Exit code: 0" in out
    assert f"CWD={project_dir.resolve()}" in out
    assert "HAS_LLM_KEY=False" in out
    assert "HAS_GEMINI_KEY=False" in out


def test_run_python_timeout_and_traversal(project_dir: Path) -> None:
    safe_write_file(project_dir, "loop.py", "import time\ntime.sleep(5)\n")
    out = run_python_file(project_dir, "loop.py", timeout=1)
    assert "[TIMEOUT]" in out

    blocked = run_python_file(project_dir, "../outside.py", timeout=2)
    assert "[LOI BAO MAT]" in blocked


def test_check_html_file(project_dir: Path) -> None:
    safe_write_file(project_dir, "style.css", "body {}")
    safe_write_file(
        project_dir,
        "index.html",
        '<!DOCTYPE html><html><head><link rel="stylesheet" href="style.css"></head><body><h1>Hi</h1></body></html>',
    )
    assert check_html_file(project_dir, "index.html").startswith("[OK]")

    safe_write_file(
        project_dir,
        "broken.html",
        '<html><body><script src="missing.js"></script></body></html>',
    )
    res = check_html_file(project_dir, "broken.html")
    assert "[LOI HTML]" in res
    assert "missing.js" in res


def test_check_html_external_assets_vs_links(project_dir: Path) -> None:
    # 1. External image -> LOI
    safe_write_file(
        project_dir,
        "ext_img.html",
        '<html><body><img src="https://via.placeholder.com/150"></body></html>',
    )
    res_img = check_html_file(project_dir, "ext_img.html")
    assert res_img.startswith("[LOI HTML]")
    assert "Tai nguyen ngoai" in res_img

    # 2. External CSS/JS -> LOI
    safe_write_file(
        project_dir,
        "ext_cdn.html",
        '<html><head><link rel="stylesheet" href="https://cdn.example.com/a.css"></head>'
        '<body><script src="https://cdn.example.com/a.js"></script></body></html>',
    )
    res_cdn = check_html_file(project_dir, "ext_cdn.html")
    assert res_cdn.startswith("[LOI HTML]")

    # 3. External CSS url() -> LOI
    safe_write_file(project_dir, "bad.css", 'body { background: url("https://example.com/bg.png"); }')
    safe_write_file(
        project_dir,
        "ext_css_url.html",
        '<html><head><link rel="stylesheet" href="bad.css"></head><body><h1>Hi</h1></body></html>',
    )
    res_css = check_html_file(project_dir, "ext_css_url.html")
    assert res_css.startswith("[LOI HTML]")

    # 4. External <a href> -> OK + canh bao nhe (KHONG loi)
    safe_write_file(
        project_dir,
        "nav_link.html",
        '<html><body><a href="https://example.com">Tai lieu</a></body></html>',
    )
    res_nav = check_html_file(project_dir, "nav_link.html")
    assert res_nav.startswith("[OK]")
    assert "Canh bao nhe" in res_nav
