"""OpenAI token counter backed by tiktoken (real BPE).

The spec's source layout places provider tokenizers under providers/tokenizers
and exposes a single TokenCounter abstraction. This module provides the
tiktoken implementation plus a deterministic heuristic fallback for models
tiktoken does not know, and a registry that picks the right one.
"""

from __future__ import annotations

import time
from collections.abc import Callable

import structlog
import tiktoken

from app.providers.tokenizers.base import TokenCounter  # noqa: F401  (re-export)

_logger = structlog.get_logger("app.tokenizer")


class HeuristicTokenCounter:
    """Deterministic, dependency-free estimate: ~4 chars per token.

    Used as a fallback when no real tokenizer exists for a model. Not exact,
    but stable and fast, which matters for the money estimate.
    """

    def count(self, model: str, text: str) -> int:
        if not text:
            return 0
        # Common LLM heuristic: 1 token ≈ 4 characters.
        return max(1, (len(text) + 3) // 4)


class OpenAITokenCounter:
    """Counts tokens using OpenAI's actual BPE encoding for the model."""

    def count(self, model: str, text: str) -> int:
        try:
            encoding = tiktoken.encoding_for_model(model)
        except KeyError as exc:  # model unknown to tiktoken
            raise ValueError(f"no tiktoken encoding for model '{model}'") from exc
        return len(encoding.encode(text, disallowed_special=()))


class ModelTokenCounter:
    """Chooses the tokenizer on every call, from the model in the request.

    One instance serves every model, so the API can build it once and pass it to
    the estimator. Rules:

    * model known to tiktoken -> exact BPE count for that model
    * model unknown to tiktoken -> heuristic (~4 chars per token)
    * tiktoken cannot load its encoding file (it downloads it on first use, so an
      offline laptop or a locked-down container fails) -> heuristic, with a
      warning, and no new download attempt for ``retry_after_seconds``
    """

    def __init__(
        self,
        *,
        retry_after_seconds: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._heuristic = HeuristicTokenCounter()
        self._retry_after = retry_after_seconds
        self._clock = clock
        self._unavailable_until: dict[str, float] = {}

    def count(self, model: str, text: str) -> int:
        if not text:
            return 0
        now = self._clock()
        if self._unavailable_until.get(model, 0.0) > now:
            return self._heuristic.count(model, text)
        try:
            encoding = tiktoken.encoding_for_model(model)
        except KeyError:  # model unknown to tiktoken
            return self._heuristic.count(model, text)
        except Exception as exc:  # encoding file could not be downloaded/loaded
            _logger.warning("tiktoken_unavailable_using_heuristic", model=model, error=str(exc))
            self._unavailable_until[model] = now + self._retry_after
            return self._heuristic.count(model, text)
        return len(encoding.encode(text, disallowed_special=()))


def get_token_counter(model: str) -> TokenCounter:
    """Return the most accurate token counter available for ``model``.

    Prefers the real tiktoken encoder; falls back to the heuristic so the
    estimate never fails on an unknown model (the pricing check still gates
    support).
    """
    try:
        tiktoken.encoding_for_model(model)
    except KeyError:
        return HeuristicTokenCounter()
    return OpenAITokenCounter()
