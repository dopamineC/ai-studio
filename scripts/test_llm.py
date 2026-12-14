"""Script kiem tra ket noi LLM that tu cau hinh trong .env."""

from __future__ import annotations

import sys
import time

from config import (
    LLMConfigError,
    LLMExecutionError,
    LLM_MODEL,
    call_with_retry,
    create_llm,
    mask_secrets,
)


def main() -> int:
    print(f"Dang kiem tra model: {LLM_MODEL}")
    prompt = "Chào bằng một câu tiếng Việt"

    try:
        llm = create_llm()
        start = time.perf_counter()
        response = call_with_retry(
            llm.call,
            messages=[{"role": "user", "content": prompt}],
            logger=lambda msg: print(msg),
        )
        elapsed = time.perf_counter() - start
    except (LLMConfigError, LLMExecutionError) as err:
        print(f"\n[LOI] {err}")
        return 1
    except Exception as err:
        print(f"\n[LOI KHONG XAC DINH] {mask_secrets(str(err))}")
        return 1

    print("\n--- KET QUA ---")
    print(f"Tra loi : {str(response).strip()}")
    print(f"Thoi gian: {elapsed:.2f}s")

    # Lay thong tin token neu CrewAI LLM cung cap
    token_info = None
    if hasattr(llm, "get_token_usage_summary"):
        try:
            token_info = llm.get_token_usage_summary()
        except Exception:
            token_info = None

    if token_info is not None:
        print(f"Token   : {token_info}")
    else:
        print("Token   : (Khong co du lieu token tu wrapper)")

    return 0


if __name__ == "__main__":
    sys.exit(main())
