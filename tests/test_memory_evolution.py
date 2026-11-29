from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager

import pytest

from genesis_core.conversation_memory import ConversationMemoryEngine
from genesis_core.memory import MemoryStore
from genesis_core.memory_evolution import MemoryEvolutionEngine, MemoryEvolutionError
from genesis_core.state import StateStore


class QueueAdapter:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.messages = []

    def chat(self, messages):
        self.messages.append(messages)
        if not self.responses:
            raise AssertionError("Unexpected model call")
        return self.responses.pop(0)


def setup(tmp_path, *responses):
    state = StateStore(tmp_path / "genesis.db")
    memories = MemoryStore(state)
    adapter = QueueAdapter(*responses)
    conversations = ConversationMemoryEngine(state, memories, adapter)
    engine = MemoryEvolutionEngine(state, memories, conversations, adapter)
    return state, memories, conversations, engine, adapter


def make_candidate(state, conversations, *, content="The user prefers Python for local-first projects.",
                   evidence="I prefer Python for my local-first projects."):
    session = state.create_session("Project decisions")
    state.add_message(session["id"], "user", evidence)
    state.add_message(session["id"], "assistant", "That sounds reasonable.")
    adapter = conversations.adapter
    adapter.responses.append(json.dumps({"candidates": [{
        "memory_type": "semantic", "content": content, "evidence": evidence,
    }]}))
    return conversations.extract(session["id"])[0]


def test_observer_verification_is_required_before_acceptance(tmp_path):
    state, memories, conversations, engine, adapter = setup(tmp_path)
    candidate = make_candidate(state, conversations)
    adapter.responses.append(json.dumps({"status": "verified", "reason": "The quote directly supports the preference."}))

    with pytest.raises(MemoryEvolutionError, match="Observer verification"):
        engine.accept_candidate(candidate["id"])

    review = engine.verify_candidate(candidate["id"])
    assert review["status"] == "verified"
    accepted = engine.accept_candidate(candidate["id"])
    assert accepted["status"] == "accepted"
    assert memories.list()[0]["content"] == candidate["content"]


def test_uncertain_observer_decision_does_not_promote_memory(tmp_path):
    state, memories, conversations, engine, adapter = setup(tmp_path)
    candidate = make_candidate(state, conversations)
    adapter.responses.append(json.dumps({"status": "uncertain", "reason": "The statement may be temporary."}))

    assert engine.verify_candidate(candidate["id"])["status"] == "uncertain"
    with pytest.raises(MemoryEvolutionError, match="Observer verification"):
        engine.accept_candidate(candidate["id"])
    assert memories.list() == []


def test_candidate_evidence_is_revalidated_before_observer_call(tmp_path):
    state, memories, conversations, engine, adapter = setup(tmp_path)
    candidate = make_candidate(state, conversations)
    with sqlite3_connect(state.database_path) as db:
        db.execute(
            "UPDATE memory_candidates SET evidence = ? WHERE id = ?",
            ("This quote is no longer present in the source.", candidate["id"]),
        )

    review = engine.verify_candidate(candidate["id"])
    assert review["status"] == "rejected"
    assert "could not be revalidated" in review["reason"]
    assert adapter.responses == []


def test_related_memory_flags_duplicates_and_possible_conflicts(tmp_path):
    state, memories, conversations, engine, _ = setup(tmp_path)
    candidate = make_candidate(state, conversations)
    memories.add("semantic", "The user prefers Python for local-first projects.")
    assert engine.related_memories(candidate["id"])["related"][0]["relation"] == "duplicate"

    other = make_candidate(
        state, conversations,
        content="The user prefers online and cloud-first projects.",
        evidence="I prefer online and cloud-first projects.",
    )
    memories.add("semantic", "The user prefers offline and cloud-first projects.")
    relations = engine.related_memories(other["id"])["related"]
    assert any(item["relation"] == "possible_conflict" for item in relations)


def test_merge_keeps_originals_inactive_and_records_audit_event(tmp_path):
    _, memories, _, engine, _ = setup(tmp_path)
    first = memories.add("semantic", "The project uses Python.")
    second = memories.add("semantic", "The project uses SQLite.")
    merged = engine.merge_memories(
        [first["id"], second["id"]],
        "The project uses Python and SQLite.",
        note="Reviewed and consolidated.",
    )

    assert merged["status"] == "active"
    assert merged["source_type"] == "memory_merge"
    assert memories.get(first["id"])["status"] == "inactive"
    assert memories.get(second["id"])["status"] == "inactive"
    events = engine.events()
    assert events[0]["event_type"] == "merge"
    assert events[0]["target_id"] == merged["id"]


def test_merge_rejects_mixed_memory_types(tmp_path):
    _, memories, _, engine, _ = setup(tmp_path)
    first = memories.add("semantic", "A durable fact.")
    second = memories.add("procedural", "A useful procedure.")
    with pytest.raises(MemoryEvolutionError, match="different types"):
        engine.merge_memories([first["id"], second["id"]], "Combined memory.")


def test_session_summary_is_separate_from_long_term_memory(tmp_path):
    state, memories, conversations, engine, adapter = setup(
        tmp_path, json.dumps({"summary": "The user chose Python and wants offline support."})
    )
    session = state.create_session("Planning")
    state.add_message(session["id"], "user", "I want Python and offline support.")
    summary = engine.summarize_session(session["id"])

    assert summary["summary"].startswith("The user chose Python")
    assert engine.latest_summary(session["id"])["id"] == summary["id"]
    assert memories.list() == []
    assert summary["source_message_ids"] == [1]


@contextmanager
def sqlite3_connect(path):
    db = sqlite3.connect(path)
    try:
        yield db
        db.commit()
    finally:
        db.close()
