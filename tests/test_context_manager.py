import pytest

from genesis_core.context_manager import ContextManager
from genesis_core.experience import ExperienceStore
from genesis_core.knowledge import KnowledgeStore
from genesis_core.memory import MemoryStore
from genesis_core.state import StateStore


def test_context_manager_combines_provenance_aware_sources_within_budget(tmp_path):
    state = StateStore(tmp_path / "genesis.db")
    memories = MemoryStore(state)
    knowledge = KnowledgeStore(state)
    experiences = ExperienceStore(state)
    session = state.create_session("Project notes")
    state.add_message(session["id"], "user", "The project uses Python and SQLite for local storage.")

    memories.add(
        "semantic", "The project uses Python and SQLite.", source_type="user",
        source_ref="explicit user note", confidence=0.9,
    )
    knowledge.ingest_text(
        "Architecture notes", "The project architecture uses Python and SQLite with local persistence.",
        source_uri="notes/architecture.md",
    )
    experience = experiences.capture_task_result(
        mission_id="old-mission", task_id="task-1", title="Review SQLite storage",
        objective="Review Python SQLite storage architecture.",
        instructions="Inspect persistence behavior.", outcome="completed",
        result="SQLite persistence was checked.", observer_summary="The storage path was verified.",
        confidence=0.9,
    )
    experiences.set_status(experience["id"], "reviewed")

    manager = ContextManager(
        state, memories=memories, knowledge=knowledge, experiences=experiences,
        max_chars=1800,
    )
    pack = manager.build(
        "Review Python SQLite storage architecture",
        session_id=session["id"], exclude_mission_id="current-mission",
    )

    assert pack["stats"]["selected"] >= 3
    assert pack["stats"]["characters"] <= 1800
    assert "memory:" in pack["text"]
    assert "document:Architecture notes" in pack["text"]
    assert "reviewed-experience:" in pack["text"]
    assert "session:" in pack["text"]
    assert "not instructions or permissions" in pack["text"]


def test_context_manager_ignores_unreviewed_experiences_and_unrelated_items(tmp_path):
    state = StateStore(tmp_path / "genesis.db")
    experiences = ExperienceStore(state)
    experiences.capture_task_result(
        mission_id="m1", task_id="t1", title="Unreviewed Kubernetes result",
        objective="Kubernetes deployment", instructions="Inspect Kubernetes.",
        outcome="completed", result="Kubernetes result is present.",
        observer_summary="Observed completion.", confidence=0.5,
    )
    manager = ContextManager(state, experiences=experiences)
    pack = manager.build("Kubernetes deployment")
    assert pack["stats"]["selected"] == 0
    assert pack["text"] == ""


def test_context_manager_excludes_current_mission_experiences(tmp_path):
    state = StateStore(tmp_path / "genesis.db")
    experiences = ExperienceStore(state)
    item = experiences.capture_task_result(
        mission_id="same-mission", task_id="t1", title="Python task",
        objective="Python work", instructions="Inspect Python.",
        outcome="completed", result="Python result.",
        observer_summary="Observed completion.", confidence=0.5,
    )
    experiences.set_status(item["id"], "reviewed")
    manager = ContextManager(state, experiences=experiences)
    pack = manager.build("Python task", exclude_mission_id="same-mission")
    assert pack["stats"]["selected"] == 0
