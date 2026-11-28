from genesis_core.config import read_settings
from genesis_core.launcher import choose_interface, collect_profile


def test_collect_profile_persists_local_profile_and_autonomy(monkeypatch, tmp_path):
    monkeypatch.setenv("GENESIS_HOME", str(tmp_path / "genesis"))
    answers = iter(["Fidel", "4", "2"])
    profile = collect_profile(input_fn=lambda _prompt: next(answers))
    settings = read_settings()
    assert profile == {"display_name": "Fidel", "discovery_source": "YouTube"}
    assert settings["profile"] == profile
    assert settings["autonomy_level"] == 2
    assert settings["first_run_completed"] is True


def test_collect_profile_skips_questions_after_first_run(monkeypatch, tmp_path):
    monkeypatch.setenv("GENESIS_HOME", str(tmp_path / "genesis"))
    answers = iter(["Name", "1", "1"])
    first = collect_profile(input_fn=lambda _prompt: next(answers))
    second = collect_profile(input_fn=lambda _prompt: (_ for _ in ()).throw(AssertionError("prompted again")))
    assert second == first


def test_choose_interface_routes_menu_choices():
    assert choose_interface(input_fn=lambda _prompt: "1") == "tui"
    assert choose_interface(input_fn=lambda _prompt: "2") == "studio"
    assert choose_interface(input_fn=lambda _prompt: "3") == "setup"
    assert choose_interface(input_fn=lambda _prompt: "0") == "quit"


def test_invalid_autonomy_defaults_to_safe_level(monkeypatch, tmp_path):
    monkeypatch.setenv("GENESIS_HOME", str(tmp_path / "genesis"))
    answers = iter(["", "", "not-a-number"])
    collect_profile(input_fn=lambda _prompt: next(answers))
    assert read_settings()["autonomy_level"] == 1
