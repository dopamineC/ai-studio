"""Ham dung chung cho viec khoi tao agent va nap skill tu skills/*.md."""

from __future__ import annotations

from pathlib import Path

from config import SKILLS_DIR


def load_skill(skill_name: str) -> str:
    """Doc noi dung skill markdown tu thu muc skills/."""
    skill_path = SKILLS_DIR / f"{skill_name}.md"
    if not skill_path.exists():
        raise FileNotFoundError(f"Khong tim thay file skill: {skill_path}")
    return skill_path.read_text(encoding="utf-8").strip()


def build_backstory(intro: str, skill_name: str) -> str:
    """Ket hop mo ta vai tro va noi dung skill markdown vao backstory cua agent."""
    skill_text = load_skill(skill_name)
    return f"{intro.strip()}\n\n=== HUONG DAN SKILL ({skill_name.upper()}) ===\n{skill_text}"


def ensure_project_dir(project_dir: Path) -> Path:
    """Chuan hoa va tao thu muc du an neu chua ton tai."""
    resolved = project_dir.resolve()
    resolved.mkdir(parents=True, exist_ok=True)
    return resolved
