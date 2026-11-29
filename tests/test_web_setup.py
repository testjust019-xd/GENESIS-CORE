import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from genesis_core import model_hub, setup_core  # noqa: E402
from genesis_core import web_setup  # noqa: E402


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("GENESIS_HOME", str(tmp_path))
    from fastapi import FastAPI

    seen = []
    app = FastAPI()
    app.include_router(web_setup.build_router(seen.append))
    web_setup._job = None
    return TestClient(app), seen


def test_state_lists_questions_models_and_locked_plugins(client):
    c, _ = client
    data = c.get("/api/setup/state").json()
    assert data["needed"] is True
    assert {o["key"] for o in data["autonomy"]} == {"careful", "balanced", "trusted"}
    assert any(o["key"] == "github" for o in data["heard_from"])
    assert data["plugins"] and not any(p["available"] for p in data["plugins"])
    assert sum(1 for m in data["models"] if m["recommended"]) == 1


def test_profile_saves_and_applies_permissions(client):
    c, seen = client
    res = c.post("/api/setup/profile", json={"name": "  Dylan  ", "heard_from": "tiktok", "autonomy": "balanced"})
    assert res.status_code == 200
    assert seen == [{"auto_allow_capabilities": ["workspace_write"]}]
    state = c.get("/api/setup/state").json()
    assert state["needed"] is False
    assert state["profile"]["name"] == "Dylan"


def test_profile_rejects_unknown_autonomy(client):
    c, _ = client
    assert c.post("/api/setup/profile", json={"name": "x", "autonomy": "wild"}).status_code == 422


def test_install_rejects_unknown_model_and_reports_status(client, monkeypatch):
    c, _ = client
    assert c.post("/api/setup/install", json={"model": "nope-9000"}).status_code == 422

    class Job(setup_core.InstallJob):
        def start(self):  # no network in tests
            self._threads = []

    monkeypatch.setattr(web_setup.setup_core, "InstallJob", Job)
    assert c.post("/api/setup/install", json={"model": None, "with_search": False}).json() == {"started": True}
    status = c.get("/api/setup/install/status").json()
    assert [s["key"] for s in status["steps"]] == ["extras"]
    assert c.post("/api/setup/install/cancel").json() == {"cancelled": True}
