"""Cau hinh LLM da provider/da agent, phan loai loi quota va co che retry an toan."""

from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, TypeVar

from crewai import LLM
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = BASE_DIR / "output"
SKILLS_DIR = BASE_DIR / "skills"

# Nap bien moi truong tu .env
load_dotenv(dotenv_path=BASE_DIR / ".env", override=True)

LLM_MODEL = os.getenv("LLM_MODEL", "gemini/gemini-3.8-flash").strip()
LLM_FALLBACK_MODEL = os.getenv("LLM_FALLBACK_MODEL", "").strip()

LLM_TEMPERATURE = float(os.getenv("LLM_TEMPERATURE", "0.2"))
LLM_MAX_TOKENS = int(os.getenv("LLM_MAX_TOKENS", "4096"))
LLM_MAX_TOKENS_DEV = int(os.getenv("LLM_MAX_TOKENS_DEV", "4096"))
LLM_REASONING_EFFORT = os.getenv("LLM_REASONING_EFFORT", "low").strip().lower()
LLM_MAX_RETRIES = int(os.getenv("LLM_MAX_RETRIES", "3"))
LLM_RETRY_BASE_DELAY = float(os.getenv("LLM_RETRY_BASE_DELAY", "2.0"))
LLM_TIMEOUT_SECONDS = int(os.getenv("LLM_TIMEOUT_SECONDS", "120"))
AGENT_MAX_ITER = int(os.getenv("AGENT_MAX_ITER", "5"))
STAGE_TIMEOUT_SECONDS = int(os.getenv("STAGE_TIMEOUT_SECONDS", "300"))
MAX_FIX_ROUNDS = int(os.getenv("MAX_FIX_ROUNDS", "2"))
MAX_REQUESTS_PER_RUN = int(os.getenv("MAX_REQUESTS_PER_RUN", "10"))
TESTER_USE_BROWSER = os.getenv("TESTER_USE_BROWSER", "true").strip().lower() in {"1", "true", "yes", "on"}

T = TypeVar("T")

_PROVIDER_KEY_ENV = {
    "gemini": "GEMINI_API_KEY",
    "groq": "GROQ_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
}


class LLMConfigError(RuntimeError):
    """Loi cau hinh LLM (thieu key, sai dinh dang model)."""


class LLMExecutionError(RuntimeError):
    """Loi khi goi LLM da duoc chuan hoa sang thong bao tieng Viet an toan."""

    def __init__(self, message: str, *, is_daily_quota: bool = False, model_name: str = "") -> None:
        super().__init__(message)
        self.is_daily_quota = is_daily_quota
        self.model_name = model_name


@dataclass(frozen=True)
class ErrorClassification:
    category: str
    retryable: bool
    is_daily_quota: bool
    retry_after: float | None
    message: str


def _all_configured_secrets() -> list[str]:
    """Thu thap tat ca API key dang co trong env de che khi log."""
    keys = ["LLM_API_KEY", *_PROVIDER_KEY_ENV.values()]
    values: list[str] = []
    for k in keys:
        v = os.getenv(k, "").strip()
        if v and v not in {"your_api_key_here", "your_gemini_api_key_here", "your_groq_api_key_here", "your_openrouter_api_key_here"}:
            values.append(v)
    return values


def mask_secrets(text: str) -> str:
    """An tat ca API key va token nhay cam truoc khi in ra log/man hinh."""
    if not text:
        return ""
    masked = str(text)
    for secret in _all_configured_secrets():
        masked = masked.replace(secret, "***REDACTED***")
    masked = re.sub(
        r"(AQ\.[A-Za-z0-9_\-]{10,}|AIza[A-Za-z0-9_\-]{10,}|sk-or-v1-[A-Za-z0-9_\-]{10,}|sk-[A-Za-z0-9_\-]{10,}|gsk_[A-Za-z0-9_\-]{10,})",
        "***REDACTED***",
        masked,
    )
    return masked


def get_model_for_agent(agent_name: str) -> str:
    """Lay ten model rieng cho tung agent (pm/designer/dev/tester), trong thi dung LLM_MODEL."""
    env_key = f"LLM_MODEL_{agent_name.strip().upper()}"
    model = os.getenv(env_key, "").strip()
    return model or LLM_MODEL


def get_agent_mode(agent_name: str) -> str:
    """Lay che do chay cua agent: 'direct' (mac dinh) hoac 'tool'."""
    env_key = f"AGENT_MODE_{agent_name.strip().upper()}"
    mode = os.getenv(env_key, "direct").strip().lower()
    return mode if mode in {"direct", "tool"} else "direct"


def get_max_tokens_for_agent(agent_name: str) -> int:
    """Doc max_tokens rieng cho tung agent (mac dinh 4096 cho Dev, hoac LLM_MAX_TOKENS)."""
    key = agent_name.strip().upper()
    raw = os.getenv(f"LLM_MAX_TOKENS_{key}", "").strip()
    if raw:
        return int(raw)
    if key == "DEV":
        return LLM_MAX_TOKENS_DEV
    return LLM_MAX_TOKENS


def get_api_key_for_model(model_name: str) -> str:
    """Chon API key theo tien to provider cua model, khong ghi de env toan cuc."""
    provider = model_name.split("/", 1)[0].lower() if "/" in model_name else ""
    env_var = _PROVIDER_KEY_ENV.get(provider)
    if env_var:
        key = os.getenv(env_var, "").strip()
        if key:
            return key
    return os.getenv("LLM_API_KEY", "").strip()


def _parse_retry_after_seconds(raw_lower: str) -> float | None:
    """Trich xuat thoi gian cho tu thong bao loi server (gioi han tran 60s)."""
    patterns = (
        r"retry-after[:\s]+([0-9]+(?:\.[0-9]+)?)",
        r"retry after[:\s]+([0-9]+(?:\.[0-9]+)?)",
        r"please retry in ([0-9]+(?:\.[0-9]+)?)s",
        r"try again in ([0-9]+(?:\.[0-9]+)?)s",
    )
    for pat in patterns:
        m = re.search(pat, raw_lower)
        if m:
            try:
                val = float(m.group(1))
                return min(max(val, 0.5), 60.0)
            except ValueError:
                pass
    return None


def classify_llm_error(exc: Exception, model_name: str | None = None) -> ErrorClassification:
    """Phan loai loi LLM: daily quota | rate limit phut | 503/timeout | 401/403 | 404."""
    target_model = model_name or LLM_MODEL
    raw = mask_secrets(str(exc)).lower()

    # 1. Loi API key (401/403) - KHONG retry
    if any(m in raw for m in (
        "api_key_invalid", "api key not valid", "invalid api key", "invalid_api_key",
        "unauthorized", "401", "403", "permission_denied", "authentication",
    )):
        return ErrorClassification(
            category="auth",
            retryable=False,
            is_daily_quota=False,
            retry_after=None,
            message=(
                f"Loi xac thuc API key (401/403) cho model '{target_model}'. "
                "Cach sua: kiem tra lai GEMINI_API_KEY / GROQ_API_KEY / OPENROUTER_API_KEY trong .env."
            ),
        )

    # 2. Loi ten model (404) - KHONG retry
    if any(m in raw for m in (
        "404", "not_found", "model_not_found", "does not exist",
        "is not found", "not supported for generatecontent", "unknown model", "invalid model",
    )):
        return ErrorClassification(
            category="model_not_found",
            retryable=False,
            is_daily_quota=False,
            retry_after=None,
            message=(
                f"Loi ten model (404): Model '{target_model}' khong ton tai hoac khong duoc ho tro. "
                "Cach sua: kiem tra lai ten model trong .env."
            ),
        )

    # 3. Het quota NGAY (RPD/TPD/daily) - KHONG retry
    if any(m in raw for m in (
        "per day", "requests per day", "requests/day", "tokens per day",
        "free_tier_requests", "generate_content_free_tier_requests",
        "rpd", "tpd", "daily limit", "daily quota",
    )):
        return ErrorClassification(
            category="daily_quota",
            retryable=False,
            is_daily_quota=True,
            retry_after=None,
            message=(
                f"Het quota NGAY cho model '{target_model}'. "
                "Han muc ngay thuong reset vao nua dem gio Pacific (khoang 14:00-15:00 gio VN voi Gemini). "
                "Cach sua ngay: doi model/provider sang Groq hoac OpenRouter trong .env (hoac cau hinh LLM_FALLBACK_MODEL)."
            ),
        )

    # 4. Rate limit theo PHUT / TPM (429 thuong) - CO retry
    if any(m in raw for m in ("429", "resource_exhausted", "rate limit", "rate_limit", "too many requests", "tpm", "rpm")):
        retry_after = _parse_retry_after_seconds(raw)
        is_tpm = any(m in raw for m in ("tpm", "tokens per minute", "token per minute", "tokens_per_minute", "token limit", "request too large"))
        msg = (
            f"Vượt giới hạn token/phút (429) cho model '{target_model}'."
            if is_tpm
            else f"Giới hạn tần suất theo phút (429) cho model '{target_model}'."
        )
        return ErrorClassification(
            category="rate_limit_minute",
            retryable=True,
            is_daily_quota=False,
            retry_after=retry_after,
            message=msg,
        )

    # 5. Loi tam thoi 503/timeout - CO retry
    if any(m in raw for m in ("503", "502", "504", "service unavailable", "overloaded", "timeout", "timed out", "connection")):
        return ErrorClassification(
            category="transient",
            retryable=True,
            is_daily_quota=False,
            retry_after=None,
            message=f"Loi ket noi hoac dich vu tam thoi (503/Timeout) voi '{target_model}'.",
        )

    # 6. Loi khac - KHONG retry
    short_detail = mask_secrets(str(exc)).splitlines()[0][:200]
    return ErrorClassification(
        category="other",
        retryable=False,
        is_daily_quota=False,
        retry_after=None,
        message=f"Loi khi goi '{target_model}': {short_detail}.",
    )


def get_llm(
    effort: str | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
    model_name: str | None = None,
    agent_name: str | None = None,
) -> LLM:
    """Khoi tao CrewAI LLM rieng cho tung agent/model voi API key tuong ung va tat retry noi bo."""
    selected_model = (model_name or (get_model_for_agent(agent_name) if agent_name else LLM_MODEL)).strip()
    if "/" not in selected_model:
        raise LLMConfigError(
            f"Model '{selected_model}' thieu tien to provider (<provider>/<model>). "
            "Vi du: groq/llama-3.3-70b-versatile hoac gemini/gemini-3.8-flash."
        )

    api_key = get_api_key_for_model(selected_model)
    if not api_key or api_key.startswith("your_"):
        provider = selected_model.split("/", 1)[0].upper()
        raise LLMConfigError(
            f"Chua cau hinh API key cho provider '{provider}' ({provider}_API_KEY) trong .env."
        )

    kwargs: dict[str, Any] = {
        "model": selected_model,
        "api_key": api_key,
        "temperature": LLM_TEMPERATURE if temperature is None else temperature,
        "max_tokens": LLM_MAX_TOKENS if max_tokens is None else max_tokens,
        "timeout": LLM_TIMEOUT_SECONDS,
        "num_retries": 0,  # Tat retry noi bo cua LiteLLM de chi dung call_with_retry
    }
    selected_effort = (LLM_REASONING_EFFORT if effort is None else effort).strip().lower()
    if selected_effort and selected_effort != "none":
        # Groq chi ho tro reasoning_effort tren dong model suy luan (gpt-oss / qwen)
        if not selected_model.startswith("groq/") or "gpt-oss" in selected_model or "qwen" in selected_model:
            kwargs["reasoning_effort"] = selected_effort

    return LLM(**kwargs)


def create_llm(
    temperature: float | None = None,
    max_tokens: int | None = None,
    effort: str | None = None,
) -> LLM:
    """Alias tuong thich nguoc cho get_llm()."""
    return get_llm(effort=effort, temperature=temperature, max_tokens=max_tokens)


def call_with_retry(
    fn: Callable[..., T],
    *args: Any,
    model_name: str | None = None,
    max_retries: int | None = None,
    base_delay: float | None = None,
    logger: Callable[[str], None] | None = None,
    **kwargs: Any,
) -> T:
    """Goi LLM voi retry/backoff (tran 60s) cho loi tam thoi; dung ngay khi het quota ngay/401/404."""
    retries = LLM_MAX_RETRIES if max_retries is None else max_retries
    delay = LLM_RETRY_BASE_DELAY if base_delay is None else base_delay
    target_model = model_name or LLM_MODEL

    for attempt in range(retries + 1):
        try:
            return fn(*args, **kwargs)
        except (LLMConfigError, LLMExecutionError):
            raise
        except Exception as exc:
            info = classify_llm_error(exc, model_name=target_model)
            if not info.retryable or attempt >= retries:
                raise LLMExecutionError(
                    info.message,
                    is_daily_quota=info.is_daily_quota,
                    model_name=target_model,
                ) from None

            wait_seconds = min(info.retry_after, 60.0) if info.retry_after is not None else min(delay * (2 ** attempt), 60.0)
            if logger:
                logger(f"[Retry {attempt + 1}/{retries}] {info.message} Doi {wait_seconds:.1f}s...")
            time.sleep(wait_seconds)

    raise LLMExecutionError("Khong the goi LLM sau nhieu lan thu lai.", model_name=target_model)
