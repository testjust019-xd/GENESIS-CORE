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
    assert estimate_tokens("a" * 100) >= 37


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


class _RecordingAdapter:
    from types import SimpleNamespace
    config = SimpleNamespace(provider="fake-local", model="context-test")

    def __init__(self):
        self.seen_messages = []

    def chat(self, messages):
        self.seen_messages = list(messages)
        return "Context handled."


def test_agent_compacts_old_history_before_inference(tmp_path):
    from genesis_core.agent import AgentRuntime
    from genesis_core.state import StateStore

    store = StateStore(tmp_path / "genesis.db")
    session = store.create_session()
    for index in range(8):
        store.add_message(session["id"], "user", f"OLD TURN {index} " + "x" * 1200)
        store.add_message(session["id"], "assistant", f"OLD ANSWER {index} " + "y" * 1200)
    adapter = _RecordingAdapter()

    AgentRuntime(
        store=store,
        adapter=adapter,
        context_budget_tokens=512,
    ).chat(session["id"], "CURRENT REQUEST")

    joined = "\\n".join(item["content"] for item in adapter.seen_messages)
    assert "CURRENT REQUEST" in joined
    assert "You are GENESIS" in joined
    assert "OLD TURN 0" not in joined
    assert "OLD ANSWER 0" not in joined
