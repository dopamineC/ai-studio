"""Dinh nghia Frontend Developer (Dev) Agent."""

from __future__ import annotations

from pathlib import Path

from crewai import Agent

from agents.base import build_backstory, ensure_project_dir
from config import AGENT_MAX_ITER, get_llm, get_max_tokens_for_agent
from tools.file_tool import create_file_tools


def create_dev_agent(
    project_dir: Path,
    effort: str | None = None,
    model_name: str | None = None,
) -> Agent:
    """Tao Dev Agent co quyen ghi/doc/liet ke file trong project_dir."""
    resolved_dir = ensure_project_dir(project_dir)
    tools = create_file_tools(resolved_dir)
    return Agent(
        role="Frontend Developer (Dev)",
        goal="Doc spec.md (va design.css neu co), lap trinh va ghi ra ma nguon website hoan chinh bang HTML/CSS/JS thuan.",
        backstory=build_backstory(
            "Ban la ky su Frontend senior viet code HTML5/CSS3/Vanilla JS sach se, "
            "khong phu thuoc CDN ngoai, dam bao mo chay ngay tren trinh duyet.",
            "dev",
        ),
        tools=tools,
        llm=get_llm(effort=effort, max_tokens=get_max_tokens_for_agent("dev"), model_name=model_name, agent_name="dev"),
        max_iter=max(AGENT_MAX_ITER, 10),
        allow_delegation=False,
        verbose=True,
    )
