"""Dinh nghia UI/UX Designer Agent."""

from __future__ import annotations

from pathlib import Path

from crewai import Agent

from agents.base import build_backstory, ensure_project_dir
from config import AGENT_MAX_ITER, get_llm
from tools.file_tool import ReadProjectFileTool, WriteProjectFileTool


def create_designer_agent(
    project_dir: Path,
    effort: str | None = None,
    model_name: str | None = None,
) -> Agent:
    """Tao Designer Agent chi co quyen doc/ghi file trong project_dir."""
    resolved_dir = ensure_project_dir(project_dir)
    tools = [
        WriteProjectFileTool(project_dir=resolved_dir),
        ReadProjectFileTool(project_dir=resolved_dir),
    ]
    return Agent(
        role="UI/UX Designer",
        goal="Doc spec.md va tao he thong style chuan CSS (design.css) hien dai, de doc, responsive.",
        backstory=build_backstory(
            "Ban la UI/UX Designer chuyen thiet ke giao dien web sach se, hai hoa mau sac "
            "va toi uu trai nghiem nguoi dung bang CSS thuan.",
            "designer",
        ),
        tools=tools,
        llm=get_llm(effort=effort, model_name=model_name, agent_name="designer"),
        max_iter=AGENT_MAX_ITER,
        allow_delegation=False,
        verbose=True,
    )
