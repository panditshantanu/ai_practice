"""Thin wrapper around the Ollama Python SDK.

We always talk to the local Ollama daemon (default ``http://localhost:11434``).
If the configured model is a cloud-hosted one (e.g. ``gemma4:31b-cloud``),
the local daemon proxies the call after ``ollama signin``; this app never
handles the cloud credentials directly.

The ``chat()`` function retries on transient cloud-side 5xx errors so a
single Ollama Cloud blip doesn't bubble up to the user.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any

from ollama import Client
from ollama._types import ResponseError

from app.settings import get_settings

logger = logging.getLogger(__name__)


@dataclass
class OllamaConfig:
    host: str
    model: str
    num_ctx: int


def _config() -> OllamaConfig:
    s = get_settings()
    return OllamaConfig(host=s.ollama_host, model=s.ollama_model, num_ctx=s.ollama_num_ctx)


def make_client() -> Client:
    cfg = _config()
    return Client(host=cfg.host)


def model_name() -> str:
    return _config().model


class CloudUnavailable(RuntimeError):
    """Raised when Ollama Cloud returned 5xx on every retry attempt."""


class DaemonUnreachable(RuntimeError):
    """Raised when the local Ollama daemon could not be reached at all."""


# Cloud 5xx is retryable; daemon connection errors are NOT retryable; 4xx
# from the cloud (model not found, unauthenticated, etc.) is NOT retryable.
_RETRY_ATTEMPTS = 3
_RETRY_BACKOFF_SECONDS = (0.6, 1.5, 3.0)


def _classify(exc: BaseException) -> str:
    """Categorize the exception so callers can render a helpful message.

    Returns one of: "transient_cloud", "auth", "not_found", "daemon", "other".
    """
    if isinstance(exc, ResponseError):
        status = getattr(exc, "status_code", None)
        msg = str(exc).lower()
        if status and status >= 500:
            return "transient_cloud"
        if status in (401, 403) or "sign in" in msg or "unauthenticated" in msg:
            return "auth"
        if status == 404 or "not found" in msg or "no such model" in msg:
            return "not_found"
        return "other"
    # httpx connect/timeout errors when the daemon is offline.
    name = type(exc).__name__.lower()
    if "connect" in name or "timeout" in name:
        return "daemon"
    return "other"


def chat(
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Send a chat completion request, retrying transient cloud 5xx errors."""
    cfg = _config()
    client = make_client()

    merged_options: dict[str, Any] = {"num_ctx": cfg.num_ctx}
    if options:
        merged_options.update(options)

    kwargs: dict[str, Any] = {
        "model": cfg.model,
        "messages": messages,
        "stream": False,
        "options": merged_options,
    }
    if tools:
        kwargs["tools"] = tools

    last_exc: BaseException | None = None
    for attempt in range(_RETRY_ATTEMPTS):
        try:
            response = client.chat(**kwargs)
            if hasattr(response, "model_dump"):
                return response.model_dump()
            return dict(response)
        except ResponseError as exc:
            last_exc = exc
            kind = _classify(exc)
            if kind != "transient_cloud":
                if kind == "auth":
                    raise CloudUnavailable(
                        f"Ollama Cloud rejected the request as unauthenticated. "
                        f"Run `ollama signin` and retry. (model={cfg.model})"
                    ) from exc
                if kind == "not_found":
                    raise CloudUnavailable(
                        f"The model {cfg.model!r} is not available on the cloud (or is mistyped). "
                        f"Run `ollama list` to see registered models."
                    ) from exc
                raise
            if attempt < _RETRY_ATTEMPTS - 1:
                wait = _RETRY_BACKOFF_SECONDS[attempt]
                logger.warning(
                    "Ollama Cloud 5xx (attempt %d/%d): %s — retrying in %.1fs",
                    attempt + 1,
                    _RETRY_ATTEMPTS,
                    exc,
                    wait,
                )
                time.sleep(wait)
                continue
        except Exception as exc:  # connection / timeout / etc.
            last_exc = exc
            kind = _classify(exc)
            if kind == "daemon":
                raise DaemonUnreachable(
                    f"Could not reach the Ollama daemon at {cfg.host}. "
                    f"Is `ollama serve` running?"
                ) from exc
            raise

    # All retries exhausted on transient cloud errors.
    raise CloudUnavailable(
        f"Ollama Cloud kept returning 5xx after {_RETRY_ATTEMPTS} attempts. "
        f"This is usually a transient issue on the cloud side — try again in a minute."
    ) from last_exc
