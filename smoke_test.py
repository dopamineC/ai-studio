"""Smoke test that cho workflow.py (khong qua Streamlit)."""

from __future__ import annotations

import sys

from workflow import run_studio


def main() -> int:
    request = "làm trang HTML hiển thị lời chào và đồng hồ"

    def on_log(agent: str, msg: str) -> None:
        print(f"[{agent}] {msg}")

    result = run_studio(request=request, project_name="smoke-clock", on_log=on_log)

    print("\n=== KET QUA SMOKE TEST ===")
    print(f"Thanh cong   : {result.success}")
    print(f"Du an        : {result.project_name}")
    print(f"Thu muc      : {result.project_dir}")
    print(f"Files        : {result.files}")
    print(f"Thoi gian    : {result.stage_timings} | Tong: {result.total_time}s")
    print(f"LLM requests : {result.llm_request_count} | Stage: {result.stage_requests} | Model: {result.model_requests}")
    print(f"Check HTML   : {result.html_check}")
    if result.error:
        print(f"Loi          : {result.error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
