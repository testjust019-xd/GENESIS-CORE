from genesis_core.app import FakeCanvas, choose_interface, run_wizard
from genesis_core.state import StateStore
from genesis_core.workbench import Workbench


def drive(function, keys, width=36, height=18):
    canvas = FakeCanvas(keys, width=width, height=height)
    try:
        function(canvas)
    except EOFError:
        pass
    return canvas


def test_first_run_works_on_a_phone_sized_terminal():
    canvas = drive(run_wizard, ["enter", "enter", "enter", ""])
    assert not canvas.seen("Please enlarge")
    text = " ".join(canvas.text().split())
    assert "Careful" in text and "GENESIS asks before every" in text


def test_selected_detail_is_not_cut_off():
    canvas = drive(choose_interface, [""])
    assert "full-screen workspace here." in " ".join(canvas.text().split())


def test_settings_selection_stays_visible_on_a_short_screen(tmp_path, monkeypatch):
    monkeypatch.setenv("GENESIS_HOME", str(tmp_path / "home"))
    store = StateStore(tmp_path / "s.db")
    canvas = FakeCanvas([], width=36, height=14)
    workbench = Workbench(canvas, None, store, store.create_session()["id"], tmp_path / "ws", "m")
    workbench.open_settings()
    workbench.handle("enter")  # model manager
    for _ in range(20):
        workbench.handle("down")
    workbench.draw()
    assert canvas.seen("› ↓")
