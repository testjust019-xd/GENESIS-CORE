import pytest

from genesis_core import workbench as wbm
from genesis_core.app import CursesCanvas, FakeCanvas
from genesis_core.state import StateStore


@pytest.fixture
def make(tmp_path):
    store = StateStore(tmp_path / "s.db")
    session = store.create_session()["id"]

    def build(width=46, height=28):
        canvas = FakeCanvas([], width=width, height=height)
        return wbm.Workbench(canvas, None, store, session, tmp_path / "ws", "test-model"), canvas

    return build


def test_pasted_newlines_do_not_send(make):
    wb, _ = make()
    wb.handle("paste:def f():\r\n\treturn 1\r\x1b")
    assert wb.draft == "def f():\n    return 1\n"
    assert not wb.busy and wb.history == []


def test_long_paste_is_wrapped_and_stays_on_screen(make):
    wb, canvas = make()
    wb.handle("paste:" + "a" * 500 + "END")
    wb.draw()
    assert canvas.seen("END") and canvas.seen("lines")


def test_layout_draft_tracks_the_cursor():
    assert wbm.layout_draft("abcdef", 6, 3) == (["abc", "def", ""], 2, 0)
    assert wbm.layout_draft("ab\ncd", 4, 10) == (["ab", "cd"], 1, 1)


def test_phone_sized_terminal_is_usable_and_tab_opens_files(make):
    wb, canvas = make(width=40, height=22)
    wb.draw()
    assert canvas.seen("What are we working on?")
    wb.handle("tab")
    assert wb.view == "files"
    wb.handle("tab")
    assert wb.view == "chat" and wb.focus == "input"


def test_copy_code_uses_the_device_clipboard(make, monkeypatch):
    wb, _ = make()
    wb.messages = [{"role": "assistant", "content": "Try:\n```sh\nls -a\n```\nDone."}]
    calls = []
    monkeypatch.setattr(wbm, "_clipboard_command", lambda action: ["clip"])
    monkeypatch.setattr(wbm.subprocess, "run", lambda cmd, **kw: calls.append(kw["input"]))
    wb.run_command("/copy code")
    assert calls == [b"ls -a"]


@pytest.mark.parametrize("stream, expected", [
    (list("\x1b[200~a\nb\x1b[201~"), "paste:a\nb"),
    (["\x1b", "\r"], "alt-enter"),
    (["\x1b"], "esc"),
])
def test_escape_sequences_are_recognised(stream, expected):
    canvas = CursesCanvas.__new__(CursesCanvas)
    canvas._pending = list(stream)
    canvas._read = lambda timeout: canvas._pending.pop(0) if canvas._pending else None
    assert canvas.key() == expected
