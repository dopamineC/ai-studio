"""Script kiem tra khoi tao 4 agent va cho Dev chay thu task nho ghi hello.html."""

from __future__ import annotations

import shutil
import sys

from crewai import Crew, Process, Task

from agents import (
    create_designer_agent,
    create_dev_agent,
    create_pm_agent,
    create_tester_agent,
)
from config import OUTPUT_DIR, call_with_retry


def main() -> int:
    project_dir = (OUTPUT_DIR / "_test_agents").resolve()
    if project_dir.exists():
        shutil.rmtree(project_dir)

    pm = create_pm_agent(project_dir)
    designer = create_designer_agent(project_dir)
    dev = create_dev_agent(project_dir)
    tester = create_tester_agent(project_dir)

    for agent in (pm, designer, dev, tester):
        assert agent.allow_delegation is False, f"{agent.role} phai co allow_delegation=False"

    print("Da khoi tao 4 agent thanh cong:")
    for agent in (pm, designer, dev, tester):
        tool_names = [t.name for t in (agent.tools or [])]
        print(f"- {agent.role}: max_iter={agent.max_iter}, tools={tool_names}")

    # Chay thu 1 task nho voi Dev de ghi hello.html qua tool
    task = Task(
        description=(
            "Dung tool write_project_file de tao file 'hello.html' trong thu muc du an "
            "chua mot trang HTML5 don gian hien thi tieu de 'Xin chao AI Studio'."
        ),
        expected_output="Da ghi file hello.html thanh cong trong thu muc du an.",
        agent=dev,
    )
    crew = Crew(agents=[dev], tasks=[task], process=Process.sequential, verbose=False)

    print("\nDang cho Dev chay task thu nghiem ghi hello.html...")
    result = call_with_retry(crew.kickoff, logger=print)
    print(f"Ket qua agent: {str(result).strip()[:200]}")

    hello_path = project_dir / "hello.html"
    if not hello_path.exists():
        print(f"[THAT BAI] Khong tim thay file {hello_path}")
        return 1

    print(f"[THANH CONG] Da tao file that tai: {hello_path} ({hello_path.stat().st_size} bytes)")
    shutil.rmtree(project_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
