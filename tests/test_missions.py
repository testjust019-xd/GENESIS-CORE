import sqlite3

import pytest

from genesis_core.missions import MissionError, MissionStore
from genesis_core.state import StateStore


def test_missions_persist_and_sort_by_priority(tmp_path):
    state = StateStore(tmp_path / "genesis.db")
    missions = MissionStore(state)
    low = missions.create("Low priority", priority=5)
    high = missions.create("Urgent task", priority=1)

    reopened = MissionStore(StateStore(tmp_path / "genesis.db"))
    items = reopened.list()

    assert [item["id"] for item in items] == [high["id"], low["id"]]


def test_mission_status_transitions(tmp_path):
    missions = MissionStore(StateStore(tmp_path / "genesis.db"))
    mission = missions.create("Research Godot")
    running = missions.set_status(mission["id"], "running")
    blocked = missions.set_status(mission["id"], "blocked")
    resumed = missions.set_status(mission["id"], "running")
    completed = missions.set_status(mission["id"], "completed")

    assert running["status"] == "running"
    assert blocked["status"] == "blocked"
    assert resumed["status"] == "running"
    assert completed["status"] == "completed"


def test_completed_mission_cannot_be_reopened(tmp_path):
    missions = MissionStore(StateStore(tmp_path / "genesis.db"))
    mission = missions.create("Finished task")
    missions.set_status(mission["id"], "running")
    missions.set_status(mission["id"], "completed")

    with pytest.raises(MissionError):
        missions.set_status(mission["id"], "running")


def test_mission_validation(tmp_path):
    missions = MissionStore(StateStore(tmp_path / "genesis.db"))
    with pytest.raises(MissionError):
        missions.create("   ")
    with pytest.raises(MissionError):
        missions.create("Bad priority", priority=9)

def test_existing_mission_database_is_migrated(tmp_path):
    database = tmp_path / "genesis.db"
    with sqlite3.connect(database) as db:
        db.execute("""
            CREATE TABLE missions (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL,
                priority INTEGER NOT NULL DEFAULT 3,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)
        db.execute(
            "INSERT INTO missions VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("legacy123", "Legacy mission", "", "planned", 3, "2026-01-01", "2026-01-01"),
        )

    missions = MissionStore(StateStore(database))
    legacy = missions.get("legacy123")
    created = missions.create("New schema mission")

    assert legacy is not None
    assert legacy["session_id"] is None
    assert created["session_id"] is None


def test_task_dependencies_are_persisted_and_validated(tmp_path):
    missions = MissionStore(StateStore(tmp_path / "genesis.db"))
    mission = missions.create("Dependency graph")
    session = StateStore(tmp_path / "genesis.db").create_session("Mission")
    tasks = missions.save_plan(mission["id"], session["id"], [
        {"title": "Gather", "instructions": "Gather evidence."},
        {"title": "Analyse", "instructions": "Analyse evidence.", "dependencies": [1]},
        {"title": "Independent", "instructions": "Check formatting."},
    ])
    assert [item["dependencies"] for item in tasks] == [[], [1], []]
    with pytest.raises(MissionError):
        missions.save_plan(mission["id"], session["id"], [
            {"title": "Invalid", "instructions": "Cannot depend on a later task.", "dependencies": [1]}
        ])


def test_task_dependencies_migrate_existing_task_table(tmp_path):
    database = tmp_path / "legacy.db"
    with sqlite3.connect(database) as db:
        db.execute("""CREATE TABLE missions (
            id TEXT PRIMARY KEY, title TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL, priority INTEGER NOT NULL DEFAULT 3,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL, session_id TEXT
        )""")
        db.execute("""CREATE TABLE mission_tasks (
            id TEXT PRIMARY KEY, mission_id TEXT NOT NULL, position INTEGER NOT NULL,
            title TEXT NOT NULL, instructions TEXT NOT NULL, status TEXT NOT NULL,
            result TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            UNIQUE(mission_id, position)
        )""")
    MissionStore(StateStore(database))
    with sqlite3.connect(database) as db:
        columns = {row[1] for row in db.execute("PRAGMA table_info(mission_tasks)")}
    assert "dependencies_json" in columns
