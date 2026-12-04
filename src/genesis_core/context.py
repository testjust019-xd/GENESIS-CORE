"""Token-budget helpers for GENESIS chat context.

This module deliberately uses a conservative, dependency-free estimate. It is not a
model tokenizer; it keeps a safety margin so the provider is less likely to reject
requests before GENESIS has a tokenizer available for the selected runtime.
"""

from __future__ import annotations

import json
import math
import os
from typing import Any

DEFAULT_INPUT_BUDGET = 3072
_MIN_INPUT_BUDGET = 512
_MAX_INPUT_BUDGET = 65536
_CHARS_PER_TOKEN = 2.7


class ContextBudgetError(ValueError):
    """Raised when protected instructions and the current turn cannot fit."""


def configured_input_budget() -> int:
    """Input-token allowance, leaving room for the model's generated answer."""
    raw = os.environ.get("GENESIS_CONTEXT_TOKENS")
    try:
        value = int(raw) if raw else DEFAULT_INPUT_BUDGET
    except (TypeError, ValueError):
        value = DEFAULT_INPUT_BUDGET
    return max(_MIN_INPUT_BUDGET, min(value, _MAX_INPUT_BUDGET))


def estimate_tokens(text: str) -> int:
    """Conservative character-based estimate; never presented as an exact token count."""
    return math.ceil(len(text) / _CHARS_PER_TOKEN)


def estimate_messages_tokens(messages: list[dict[str, str]]) -> int:
    return sum(estimate_tokens(str(item.get("content", ""))) + 8 for item in messages)


def bounded_payload(value: Any, max_chars: int = 6000) -> str:
    """Serialize untrusted tool/research data with a clear truncation marker."""
    rendered = json.dumps(value, ensure_ascii=False, default=str)
    if len(rendered) <= max_chars:
        return rendered
    marker = "\\n...[GENESIS: payload truncated to protect the model context]...\\n"
    keep = max(0, max_chars - len(marker))
    head = keep * 3 // 4
    tail = keep - head
    return rendered[:head] + marker + (rendered[-tail:] if tail else "")


def fit_messages(
    messages: list[dict[str, str]],
    max_tokens: int | None = None,
) -> list[dict[str, str]]:
    """Fit chat history while preserving system instructions and the current turn.

    Oldest user/assistant turns are removed first, preferably as complete pairs.
    System messages (tool catalogue, grounding instructions and safety boundaries)
    are never discarded or rewritten. If protected context plus the latest user turn
    cannot fit, fail clearly instead of silently corrupting instructions or the request.
    """
    budget = max_tokens if max_tokens is not None else configured_input_budget()
    if budget < _MIN_INPUT_BUDGET:
        raise ValueError(f"Context input budget must be at least {_MIN_INPUT_BUDGET} tokens.")
    fitted = [dict(item) for item in messages]
    while estimate_messages_tokens(fitted) > budget:
        removable = [
            index for index, item in enumerate(fitted)
            if item.get("role") in {"user", "assistant"}
        ]
        if len(removable) <= 1:
            estimate = estimate_messages_tokens(fitted)
            raise ContextBudgetError(
                "GENESIS context is too large even after older conversation turns were "
                f"compacted (about {estimate} estimated input tokens; budget {budget}). "
                "Shorten the current request or reduce retrieved context/tool output. "
                "The estimate is approximate, not the model's exact tokenizer count."
            )
        oldest = removable[0]
        del fitted[oldest]
        # If the oldest item was a user message, remove its paired assistant answer too.
        if oldest < len(fitted) and fitted[oldest].get("role") == "assistant":
            remaining = sum(item.get("role") in {"user", "assistant"} for item in fitted)
            if remaining > 1:
                del fitted[oldest]
    return fitted
