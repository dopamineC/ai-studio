"""Dinh nghia Product Manager (PM) Agent."""

from __future__ import annotations

from pathlib import Path

from crewai import Agent

from agents.base import build_backstory, ensure_project_dir
from config import AGENT_MAX_ITER, get_llm
from tools.file_tool import ReadProjectFileTool, WriteProjectFileTool


def create_pm_agent(
    project_dir: Path,
    effort: str | None = None,
    model_name: str | None = None,
) -> Agent:
    """Tao PM Agent chi co quyen doc/ghi file trong project_dir."""
    resolved_dir = ensure_project_dir(project_dir)
    tools = [
        WriteProjectFileTool(project_dir=resolved_dir),
        ReadProjectFileTool(project_dir=resolved_dir),
    ]
    return Agent(
        role="Product Manager (PM)",
        goal="Phan tich yeu cau nguoi dung va viet tai lieu dac ta chi tiet spec.md trong thu muc du an.",
        backstory=build_backstory(
            "Ban la Product Manager giau kinh nghiem, gioi chuyen hoa yeu cau tu nhien "
            "thanh dac ta ky thuat ro rang, kha thi cho doi ngu thiet ke va lap trinh.",
            "pm",
        ),
        tools=tools,
        llm=get_llm(effort=effort, model_name=model_name, agent_name="pm"),
        max_iter=AGENT_MAX_ITER,
        allow_delegation=False,
        verbose=True,
    )
