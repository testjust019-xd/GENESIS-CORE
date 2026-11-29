import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi import HTTPException  # noqa: E402

from genesis_core import setup_core, web_setup  # noqa: E402


class Api:
    """Calls the router's endpoint functions directly (no HTTP client needed)."""

    def __init__(self, router):
        self.routes = {(next(iter(r.methods)), r.path): r.endpoint for r in router.routes}

    def get(self, path):
        return self.routes[("GET", "/api/setup" + path)]()

    def post(self, path, body=None):
        endpoint = self.routes[("POST", "/api/setup" + path)]
        return endpoint(body) if body is not None else endpoint()


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("GENESIS_HOME", str(tmp_path))
    seen = []
    web_setup._job = None
    client = Api(web_setup.build_router(seen.append))
    client.seen = seen
    return client


def test_state_lists_questions_models_and_locked_plugins(api):
    data = api.get("/state")
    assert data["needed"] is True
    assert {o["key"] for o in data["autonomy"]} == {"careful", "balanced", "trusted", "explorer"}
    assert any(o["key"] == "github" for o in data["heard_from"])
    assert data["plugins"] and not any(p["available"] for p in data["plugins"])
    assert sum(1 for m in data["models"] if m["recommended"]) == 1


def test_profile_saves_and_applies_permissions(api):
    api.post("/profile", web_setup.ProfileInput(name="  Dylan  ", heard_from="tiktok", autonomy="balanced"))
    assert api.seen == [{"auto_allow_capabilities": ["workspace_write"]}]
    state = api.get("/state")
    assert state["needed"] is False
    assert state["profile"]["name"] == "Dylan"


def test_profile_rejects_unknown_autonomy(api):
    with pytest.raises(HTTPException) as err:
        api.post("/profile", web_setup.ProfileInput(name="x", autonomy="wild"))
    assert err.value.status_code == 422


def test_install_rejects_unknown_model_and_reports_status(api, monkeypatch):
    with pytest.raises(HTTPException) as err:
        api.post("/install", web_setup.InstallInput(model="nope-9000"))
    assert err.value.status_code == 422

    class Job(setup_core.InstallJob):
        def start(self):  # no network in tests
            self._threads = []

    monkeypatch.setattr(web_setup.setup_core, "InstallJob", Job)
    assert api.post("/install", web_setup.InstallInput(model=None, with_search=False)) == {"started": True}
    status = api.get("/install/status")
    assert [s["key"] for s in status["steps"]] == ["extras"]
    assert api.post("/install/cancel") == {"cancelled": True}
