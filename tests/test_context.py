import pytest

from genesis_core.context import (
    ContextBudgetError,
    bounded_payload,
    estimate_messages_tokens,
    estimate_tokens,
    fit_messages,
)


def test_estimate_tokens_is_conservative_and_nonzero():
    assert estimate_tokens("") == 0
    assert estimate_tokens("a" * 100) >= 31


def test_fit_messages_preserves_system_instructions_and_latest_turn():
    messages = [
        {"role": "system", "content": "CORE SAFETY AND TOOL RULES"},
        {"role": "user", "content": "old " * 600},
        {"role": "assistant", "content": "old answer " * 600},
        {"role": "user", "content": "current request"},
    ]
    fitted = fit_messages(messages, max_tokens=512)
    assert fitted[0] == messages[0]
    assert fitted[-1] == messages[-1]
    assert all(item["role"] == "system" or item["content"] == "current request"
               for item in fitted)
    assert estimate_messages_tokens(fitted) <= 512


def test_fit_messages_fails_instead_of_dropping_system_or_current_request():
    messages = [
        {"role": "system", "content": "protected " * 1000},
        {"role": "user", "content": "current request"},
    ]
    with pytest.raises(ContextBudgetError, match="current request"):
        fit_messages(messages, max_tokens=512)


def test_bounded_payload_marks_truncation_and_respects_limit():
    rendered = bounded_payload({"data": "x" * 5000}, max_chars=500)
    assert len(rendered) <= 500
    assert "payload truncated" in rendered
