"""Dinh nghia QA Tester Agent."""

from __future__ import annotations

from pathlib import Path

from crewai import Agent

from agents.base import build_backstory, ensure_project_dir
from config import AGENT_MAX_ITER, get_llm
from tools.file_tool import ListProjectFilesTool, ReadProjectFileTool
from tools.run_tool import create_run_tools


def create_tester_agent(
    project_dir: Path,
    effort: str | None = None,
    model_name: str | None = None,
) -> Agent:
    """Tao Tester Agent chi co quyen doc/liet ke file va chay tool kiem tra (KHONG duoc ghi code)."""
    resolved_dir = ensure_project_dir(project_dir)
    tools = [
        ReadProjectFileTool(project_dir=resolved_dir),
        ListProjectFilesTool(project_dir=resolved_dir),
        *create_run_tools(resolved_dir),
    ]
    return Agent(
        role="QA Tester",
        goal="Kiem tra ma nguon va cau truc HTML/Python doi chieu voi spec.md, xuat bao cao PASS/FAIL cu the.",
        backstory=build_backstory(
            "Ban la ky su QA ky tinh, luon kiem tra bang chung thuc te qua tool "
            "va chi ra chinh xac loi o file nao de Dev sua.",
            "tester",
        ),
        tools=tools,
        llm=get_llm(effort=effort, model_name=model_name, agent_name="tester"),
        max_iter=AGENT_MAX_ITER,
        allow_delegation=False,
        verbose=True,
    )
