import time

import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi import HTTPException  # noqa: E402

from genesis_core import explorer, web_explorer  # noqa: E402
from genesis_core.research import ResearchEngine  # noqa: E402
from genesis_core.state import StateStore  # noqa: E402


class Provider:
    name = "fake"

    def search(self, query, limit=8):
        return [{"title": "T", "url": "https://example.org/x", "snippet": "s", "published_at": None, "provider": "fake"}]


class Api:
    def __init__(self, router):
        self.routes = {(next(iter(r.methods)), r.path): r.endpoint for r in router.routes}

    def call(self, method, path, *args):
        return self.routes[(method, "/api/explorer" + path)](*args)


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("GENESIS_HOME", str(tmp_path))
    state = StateStore(tmp_path / "s.db")
    engine = explorer.ExplorerEngine(state, research=ResearchEngine(state, provider=Provider()))
    applied = []
    client = Api(web_explorer.build_router(engine, applied.append))
    client.engine, client.applied = engine, applied
    return client


def test_state_seeds_topics_and_level_toggle_applies_permissions(api):
    st = api.call("GET", "/state")
    assert st["enabled"] is False and {t["kind"] for t in st["topics"]} == {"trends", "language", "custom"}
    st = api.call("POST", "/level", web_explorer.LevelInput(enabled=True))
    assert st["level"] and st["enabled"]
    assert api.applied[-1] == {"auto_allow_capabilities": ["workspace_write", "research_network"]}
    assert api.call("POST", "/pause", web_explorer.PauseInput(paused=True))["enabled"] is False
    assert api.call("POST", "/level", web_explorer.LevelInput(enabled=False))["level"] is False


def test_run_in_background_fills_inbox_and_approval_adds_to_library(api):
    api.call("GET", "/state")
    assert api.call("POST", "/run", web_explorer.RunInput())["started"]
    for _ in range(100):
        if not api.call("GET", "/state")["running"]:
            break
        time.sleep(0.05)
    notes = api.call("GET", "/inbox", "pending")["notes"]
    assert len(notes) == 1
    api.call("POST", "/inbox/{item_id}", notes[0]["id"], web_explorer.DecisionInput(decision="approve"))
    assert api.engine.knowledge.list_documents()
    assert api.call("GET", "/inbox", "pending")["notes"] == []
    assert any(e["action"] == "inbox_approved" for e in api.call("GET", "/audit", 20)["entries"])


def test_invalid_inputs_are_rejected(api):
    with pytest.raises(HTTPException) as err:
        api.call("POST", "/inbox/{item_id}", "x", web_explorer.DecisionInput(decision="maybe"))
    assert err.value.status_code == 422
    with pytest.raises(HTTPException):
        api.call("POST", "/topics", web_explorer.TopicInput(title="", query="q"))
    st = api.call("POST", "/budgets", web_explorer.BudgetsInput(max_runs_per_day=999))
    assert st["budgets"]["max_runs_per_day"] == 48
