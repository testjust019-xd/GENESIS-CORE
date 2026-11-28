import time

import pytest

from genesis_core import app, model_hub, provisioning, setup_core
from genesis_core.app import FakeCanvas
from genesis_core.config import read_settings
from genesis_core.tools import PermissionManager, ToolSpec


@pytest.fixture(autouse=True)
def home(monkeypatch, tmp_path):
    monkeypatch.setenv("GENESIS_HOME", str(tmp_path / "home"))


def spec(capability: str, risk: str) -> ToolSpec:
    return ToolSpec("t", "d", {"type": "object", "properties": {}, "additionalProperties": False},
                    lambda _: {}, capabilities=frozenset({capability}), risk=risk)


# ---- autonomy and profile
def test_default_autonomy_asks_for_everything_that_changes_state():
    manager = PermissionManager(setup_core.permission_profile({}))
    assert manager.decide(spec("workspace_write", "write")).action == "approval_required"
    assert manager.decide(spec("workspace_read", "read")).action == "allow"


def test_balanced_allows_workspace_writes_but_asks_for_network():
    manager = PermissionManager(setup_core.permission_profile({"profile": {"autonomy": "balanced"}}))
    assert manager.decide(spec("workspace_write", "write")).action == "allow"
    assert manager.decide(spec("research_network", "network")).action == "approval_required"


def test_trusted_allows_network_and_deny_rules_still_win():
    profile = setup_core.permission_profile({"profile": {"autonomy": "trusted"}})
    assert PermissionManager(profile).decide(spec("research_network", "network")).action == "allow"
    profile["deny_capabilities"] = ["research_network"]
    assert PermissionManager(profile).decide(spec("research_network", "network")).action == "deny"
    assert PermissionManager({**profile, "deny_all": True}).decide(spec("workspace_write", "write")).action == "deny"


def test_save_profile_persists_and_validates():
    assert setup_core.setup_needed()
    setup_core.save_profile("  Dylan   K ", "github", "balanced")
    saved = read_settings()
    assert saved["profile"] == {"name": "Dylan K", "heard_from": "github", "autonomy": "balanced"}
    assert saved["onboarding_completed"] is True and not setup_core.setup_needed()
    setup_core.save_profile("D", "not-a-source", "careful")
    assert read_settings()["profile"]["heard_from"] is None
    with pytest.raises(ValueError):
        setup_core.save_profile("D", None, "root")


# ---- wizard
def test_wizard_collects_answers_with_defaults_and_choices():
    keys = [
        "enter",                                  # welcome
        *["backspace"] * 40, "D", "y", "l", "enter",  # name: Dyl
        "down", "enter",                          # heard from: second option
        "down", "enter",                          # autonomy: balanced
        "enter",                                  # plugins (informational)
        "enter",                                  # model: recommended
    ]
    canvas = FakeCanvas(keys)
    result = app.run_wizard(canvas, memory_total_bytes=8 * model_hub.GB)
    assert result.name == "Dyl"
    assert result.heard_from == "search"
    assert result.autonomy == "balanced"
    assert result.model.key == model_hub.recommend(8 * model_hub.GB).key
    assert canvas.seen("Plugins") and canvas.seen("soon")
    assert canvas.seen("How did you hear about GENESIS?")


def test_wizard_back_and_quit():
    canvas = FakeCanvas(["enter", "esc", "ctrl-c"])
    assert app.run_wizard(canvas) is None
    assert canvas.seen("Welcome to GENESIS")


def test_wizard_skip_model_and_heavy_models_are_flagged():
    options, default = app.model_options(2 * model_hub.GB)
    assert options[-1].value is None and options[-1].label == "Skip for now"
    assert any("too heavy" in o.detail for o in options)
    assert options[default].value.min_ram_gb <= 2.0


def test_small_terminal_asks_to_enlarge():
    canvas = FakeCanvas(["ctrl-c"], width=30, height=10)
    with pytest.raises(app.Aborted):
        app.choose(canvas, "q", [app.Option("a")])
    assert canvas.seen("enlarge")


def test_launcher_choice_remember_toggle():
    canvas = FakeCanvas(["down", "r", "enter"])
    assert app.choose_interface(canvas) == ("web", True)
    assert app.choose_interface(FakeCanvas(["enter"])) == ("terminal", False)
    assert app.choose_interface(FakeCanvas(["ctrl-c"])) is None


# ---- install
class StubJob(setup_core.InstallJob):
    def _do_engine(self):
        return "done", "ready"

    def _do_model(self):
        for done in range(0, 101, 25):
            self._progress("model")(done, 100)
            time.sleep(0.01)
        return "done", "model.gguf"

    def _do_extras(self):
        return "done", "ready"

    def _do_search(self):
        return "skipped", "needs Docker"


def model():
    return model_hub.CATALOG[0]


def test_install_screen_shows_progress_tips_and_summary():
    job = StubJob(model=model())
    canvas = FakeCanvas([""] * 300 + ["enter"])
    assert app.run_install(canvas, job) == "done"
    assert canvas.seen("Language engine") and canvas.seen("Did you know?")
    assert app.install_summary(canvas, job, "done") == "continue"
    assert canvas.seen("GENESIS is ready")


def test_install_failure_offers_retry_and_continue():
    class Broken(StubJob):
        def _do_model(self):
            raise model_hub.HubError("disk full")

    job = Broken(model=model())
    canvas = FakeCanvas([""] * 300)
    assert app.run_install(canvas, job) == "failed"
    assert job.failed[0].detail == "disk full"
    canvas = FakeCanvas(["down", "enter"])
    assert app.install_summary(canvas, job, "failed") == "continue"
    assert canvas.seen("Some steps did not finish")


def test_cancelling_stops_a_download_and_keeps_partial():
    class Slow(StubJob):
        def _do_model(self):
            for done in range(1000):
                self._progress("model")(done, 1000)
                time.sleep(0.01)
            return "done", "x"

    job = Slow(model=model())
    canvas = FakeCanvas([""] * 3 + ["esc"])
    assert app.run_install(canvas, job) == "cancelled"
    assert [s.status for s in job.snapshot() if s.key == "model"] == ["skipped"]


def test_full_setup_flow_saves_settings(monkeypatch):
    keys = ["enter", "enter", "enter", "enter", "enter", "enter"] + [""] * 300 + ["enter"]
    canvas = FakeCanvas(keys)
    ready = app.run_setup_flow(canvas, 8 * model_hub.GB, make_job=lambda r: StubJob(model=r.model))
    assert ready is True
    saved = read_settings()
    assert saved["onboarding_completed"] and saved["profile"]["autonomy"] == "careful"


def test_setup_flow_not_saved_when_user_quits_on_failure():
    class Broken(StubJob):
        def _do_extras(self):
            raise provisioning.ProvisionError("pip is offline")

    keys = ["enter"] * 6 + [""] * 300 + ["down", "down", "enter"]
    ready = app.run_setup_flow(FakeCanvas(keys), 8 * model_hub.GB, make_job=lambda r: Broken(model=r.model))
    assert ready is False and setup_core.setup_needed()


# ---- InstallJob with real steps
def test_install_job_runs_real_steps_with_stubbed_installers(monkeypatch, tmp_path):
    monkeypatch.setattr(provisioning, "ensure_engine", lambda report=None, progress=None: provisioning.Step("e", "ready"))
    monkeypatch.setattr(provisioning, "ensure_extra", lambda extra, report=None: provisioning.Step(extra, "ready"))
    monkeypatch.setattr(provisioning, "ensure_searxng", lambda report=None: provisioning.Step("s", "skipped", "needs Docker"))
    target = tmp_path / "m.gguf"
    target.write_text("x")
    monkeypatch.setattr(model_hub, "download", lambda m, progress=None: target)
    job = setup_core.InstallJob(model=model())
    job.start()
    assert job.wait(5)
    statuses = {s.key: s.status for s in job.snapshot()}
    assert statuses == {"engine": "done", "model": "done", "extras": "done", "search": "skipped"}
    assert read_settings()["native"] == {"file": "m.gguf"}


def test_install_job_without_model_only_prepares_tools(monkeypatch):
    monkeypatch.setattr(provisioning, "ensure_extra", lambda extra, report=None: provisioning.Step(extra, "ready"))
    job = setup_core.InstallJob(model=None, with_search=False)
    assert [s.key for s in job.snapshot()] == ["extras"]
    job.start()
    assert job.wait(5) and not job.failed


def test_bare_genesis_without_a_terminal_prints_help(capsys):
    from genesis_core.cli import main

    assert main([]) == 0
    assert "usage: genesis" in capsys.readouterr().out
