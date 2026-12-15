from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from contextlib import asynccontextmanager
from pathlib import Path

import fcntl
from pydantic_ai.messages import ModelMessage, ModelResponse
from pydantic_ai.models.google import GoogleModel
from pydantic_ai.models import ModelRequestParameters
from pydantic_ai.providers.google import GoogleProvider
from pydantic_ai.settings import ModelSettings

ROOT = Path(__file__).resolve().parents[2]
STATE_DIR = ROOT / "data" / "rate_limits"
STATE_FILE = STATE_DIR / "gemini_state.json"
LOCK_FILE = STATE_DIR / "gemini_state.lock"

logger = logging.getLogger("jobhunter.gemini_rate_limiter")
MAX_RETRIES = 3


def _interval() -> float:
    try:
        return max(7.5, float(os.getenv("GEMINI_MIN_INTERVAL_SECONDS", "7.5")))
    except ValueError:
        return 7.5


def _read_state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"next_request_at": 0.0, "blocked_until": 0.0}


def _write_state(state: dict) -> None:
    temporary = STATE_FILE.with_suffix(".tmp")
    temporary.write_text(json.dumps(state), encoding="utf-8")
    os.replace(temporary, STATE_FILE)


def acquire_request_slot_sync() -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)

    while True:
        with LOCK_FILE.open("a+") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)

            try:
                state = _read_state()
                current = time.time()
                allowed_at = max(
                    float(state.get("next_request_at", 0)),
                    float(state.get("blocked_until", 0)),
                )

                if current >= allowed_at:
                    state["next_request_at"] = current + _interval()
                    _write_state(state)
                    return

                wait_seconds = allowed_at - current
            finally:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)

        time.sleep(max(0.2, wait_seconds))


async def acquire_request_slot() -> None:
    await asyncio.to_thread(acquire_request_slot_sync)


def _http_status(error: Exception) -> int | None:
    """Read HTTP status from common SDK attributes, causes, or Google error text."""
    current: Exception | None = error

    for _ in range(5):
        if current is None:
            break

        candidates = (
            getattr(current, "status_code", None),
            getattr(current, "code", None),
            getattr(getattr(current, "response", None), "status_code", None),
        )
        for candidate in candidates:
            try:
                status = int(candidate)
            except (TypeError, ValueError):
                continue
            if status in (429, 503):
                return status

        message = str(current).lower()
        if re.search(r"\\b429\\b", message) or any(term in message for term in (
            "resource_exhausted", "quota exceeded", "rate limit",
        )):
            return 429
        if re.search(r"\\b503\\b", message) or "service unavailable" in message:
            return 503
        if "unavailable" in message and ("google" in message or "gemini" in message):
            return 503

        current = getattr(current, "__cause__", None)

    return None


def is_rate_limit_error(error: Exception) -> bool:
    """Compatibility helper for callers interested specifically in HTTP 429."""
    return _http_status(error) == 429


def is_retryable_error(error: Exception) -> bool:
    """Gemini transient errors that may be retried under the shared limiter."""
    return _http_status(error) in (429, 503)


def retry_delay(error: Exception, attempt: int = 0) -> float:
    message = str(error)

    patterns = (
        r"retry in\\s+([\\d.]+)\\s*s",
        r"retryDelay['\\"]?\\s*[:=]\\s*['\\"]?([\\d.]+)\\s*s",
        r"retry after\\s+([\\d.]+)",
    )

    for pattern in patterns:
        match = re.search(pattern, message, re.IGNORECASE)
        if match:
            return max(10.0, float(match.group(1)) + 3.0)

    status = _http_status(error)
    if status == 503:
        # 503 is service overload/unavailability: 15s, 30s, 60s...
        return min(15.0 * (2 ** max(0, attempt)), 120.0)
    # Keep a conservative default for 429 when the provider omits Retry-After.
    return min(60.0 * (2 ** max(0, attempt)), 300.0)


def defer_requests(seconds: float) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    until = time.time() + max(1.0, seconds)

    with LOCK_FILE.open("a+") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)

        try:
            state = _read_state()
            state["blocked_until"] = max(
                float(state.get("blocked_until", 0)),
                until,
            )
            state["next_request_at"] = max(
                float(state.get("next_request_at", 0)),
                until,
            )
            _write_state(state)
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def call_with_retry_sync(operation):
    """Executa uma operação síncrona com retentativa e limitador compartilhado."""

    for attempt in range(MAX_RETRIES + 1):
        acquire_request_slot_sync()

        try:
            return operation()

        except Exception as error:
            status = _http_status(error)
            if status not in (429, 503):
                raise

            if attempt >= MAX_RETRIES:
                raise

            delay = retry_delay(error, attempt)
            logger.warning(
                "Gemini HTTP %s: aguardando %.1f segundos antes da retentativa %d/%d.",
                status,
                delay,
                attempt + 1,
                MAX_RETRIES,
            )
            defer_requests(delay)

    raise RuntimeError("Limite de tentativas do Gemini atingido.")


async def _wait_after_retryable_error(error: Exception, attempt: int) -> None:
    status = _http_status(error) or 0
    delay = retry_delay(error, attempt)
    defer_requests(delay)

    logger.warning(
        "Gemini HTTP %s: aguardando %.1f segundos. Tentativa %d/%d.",
        status,
        delay,
        attempt + 1,
        MAX_RETRIES + 1,
    )

    await asyncio.sleep(delay)


class RateLimitedGoogleModel(GoogleModel):
    """GoogleModel com controle global de frequência e retentativa de 429."""

    async def request(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
    ) -> ModelResponse:
        for attempt in range(MAX_RETRIES + 1):
            await acquire_request_slot()

            try:
                return await super().request(
                    messages,
                    model_settings,
                    model_request_parameters,
                )
            except Exception as error:
                if not is_retryable_error(error):
                    raise

                if attempt >= MAX_RETRIES:
                    raise

                await _wait_after_retryable_error(error, attempt)

        raise RuntimeError("Limite de tentativas do Gemini atingido.")

    @asynccontextmanager
    async def request_stream(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
        run_context=None,
    ):
        # O Browser Use usa request() no fluxo normal.
        # Mantemos o controle de frequência também para chamadas em streaming.
        await acquire_request_slot()

        async with super().request_stream(
            messages,
            model_settings,
            model_request_parameters,
            run_context=run_context,
        ) as response:
            yield response


def create_rate_limited_google_model(model_name: str) -> RateLimitedGoogleModel:
    api_key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")

    if not api_key:
        raise RuntimeError("Chave do Gemini não encontrada.")

    provider = GoogleProvider(api_key=api_key)

    return RateLimitedGoogleModel(
        model_name,
        provider=provider,
    )
