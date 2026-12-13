"""CLI chay rieng tung stage tren thu muc du an co san de tiet kiem quota khi debug."""

from __future__ import annotations

import argparse
import sys

from workflow import run_studio


def main() -> int:
    parser = argparse.ArgumentParser(description="Chay mot stage cu the cua AI Software Studio.")
    parser.add_argument("--project", required=True, help="Ten thu muc du an trong output/")
    parser.add_argument(
        "--stage",
        required=True,
        choices=["pm", "designer", "dev", "tester"],
        help="Stage can chay: pm | designer | dev | tester",
    )
    parser.add_argument("--request", default="", help="Yeu cau nguoi dung (bat buoc neu --stage pm)")
    args = parser.parse_args()

    result = run_studio(
        request=args.request,
        project_name=args.project,
        on_log=lambda agent, msg: print(f"[{agent}] {msg}"),
        stages=[args.stage],
        reuse_existing=True,
    )

    print("\n=== KET QUA STAGE ===")
    print(f"Trang thai   : {'THANH CONG' if result.success else 'THAT BAI'}")
    print(f"Thu muc      : {result.project_dir}")
    print(f"Files        : {result.files}")
    print(f"Thoi gian    : {result.stage_timings} | Tong: {result.total_time}s")
    print(f"So request   : {result.llm_request_count} | Theo stage: {result.stage_requests} | Theo model: {result.model_requests}")
    if result.html_check:
        print(f"Check HTML   : {result.html_check}")
    if result.error:
        print(f"Loi          : {result.error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
