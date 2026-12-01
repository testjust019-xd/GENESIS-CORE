import time

import pytest

from genesis_core.app import FakeCanvas
from genesis_core.state import StateStore
from genesis_core.workbench import Workbench, styled_lines, write_diff_lines


class FakeAgent:
    def __init__(self, store, reply="Done.\n```python\nprint(1)\n```", wait_for_cancel=False, tool=None):
        self.store, self.reply, self.wait_for_cancel, self.tool = store, reply, wait_for_cancel, tool
        self.approved = None

    def chat(self, session_id, content, on_token=None, on_activity=None, on_approval=None):
        self.store.add_message(session_id, "user", content)
        if self.tool:
            on_activity({"type": "tool_start", "tool": self.tool["tool"], "arguments": self.tool["arguments"]})
            self.approved = on_approval(self.tool)
            on_activity({"type": "tool", "tool": self.tool["tool"], "status": "completed"})
        if self.wait_for_cancel:
            for _ in range(200):
                on_token("x")
                time.sleep(0.01)
        for ch in self.reply:
            on_token(ch)
        self.store.add_message(session_id, "assistant", self.reply)
        return self.reply


@pytest.fixture
def env(tmp_path):
    store = StateStore(tmp_path / "s.db")
    session = store.create_session()
    return store, session["id"], tmp_path / "ws"


def make(env, keys, agent=None, **kw):
    store, sid, ws = env
    canvas = FakeCanvas(keys, width=100, height=30)
    wb = Workbench(canvas, agent or FakeAgent(store), store, sid, ws, "test-model", **kw)
    return wb, canvas


def run(wb):
    try:
        wb.run()
    except EOFError:
        wb.quit = True


def idle(n):
    return [""] * n


def test_styled_lines_renders_code_and_warnings():
    lines = styled_lines([{"role": "assistant", "content": "# Title\nWarning: careful\n- item\n```py\nx = 1\n```"}], 60)
    styles = dict((t.strip(), s) for t, s in lines)
    assert styles["Title"] == "title"
    assert styles["Warning: careful"] == "warn"
    assert styles["• item"] == "plain"
    assert any(s == "code" and "x = 1" in t for t, s in lines)


def test_empty_state_and_quit(env):
    wb, canvas = make(env, ["f10"])
    run(wb)
    assert canvas.seen("What are we working on?")
    assert canvas.seen("test-model")


def test_send_streams_and_shows_reply(env):
    keys = list("hi") + ["enter"] + idle(60) + ["f10"]
    wb, canvas = make(env, keys)
    run(wb)
    assert canvas.seen("you")
    assert canvas.seen("print(1)")


def test_backslash_enter_adds_newline_and_history(env):
    wb, _ = make(env, list("a\\") + ["enter"] + list("b"))
    run(wb)
    assert wb.draft == "a\nb"
    wb.draft, wb.cursor = "", 0
    wb.history = ["one", "two"]
    wb.handle("up")
    assert wb.draft == "two"
    wb.handle("up")
    assert wb.draft == "one"
    wb.handle("down")
    wb.handle("down")
    assert wb.draft == ""


def test_slash_popup_and_new_session(env):
    store, sid, _ = env
    wb, canvas = make(env, ["/", "n", "e", "w", "enter"] + idle(2) + ["f10"])
    run(wb)
    assert wb.session_id != sid
    assert canvas.seen("/new")


def test_unknown_command_toasts(env):
    wb, canvas = make(env, list("/zzz") + ["enter", "", "f10"])
    run(wb)
    assert canvas.seen("Unknown command")


def test_approval_modal_with_diff_and_approve(env):
    store, sid, ws = env
    ws.mkdir(parents=True, exist_ok=True)
    (ws / "a.txt").write_text("old\n", encoding="utf-8")
    tool = {"id": "1", "tool": "workspace.write_file", "reason": "edit",
            "arguments": {"path": "a.txt", "content": "new\n"}}
    agent = FakeAgent(store, reply="ok", tool=tool)
    keys = list("go") + ["enter"] + idle(12) + ["y"] + idle(30) + ["f10"]
    wb, canvas = make(env, keys, agent)
    run(wb)
    assert canvas.seen("wants to run workspace.write_file")
    assert canvas.seen("-old") and canvas.seen("+new")
    assert agent.approved is True


def test_approval_reject_and_always(env):
    store, _, _ = env
    tool = {"id": "1", "tool": "t", "arguments": {"q": 1}}
    agent = FakeAgent(store, reply="ok", tool=tool)
    wb, _ = make(env, list("go") + ["enter"] + idle(12) + ["n"] + idle(30) + ["f10"], agent)
    run(wb)
    assert agent.approved is False
    agent2 = FakeAgent(store, reply="ok", tool=tool)
    wb2, _ = make(env, list("go") + ["enter"] + idle(12) + ["a"] + idle(30) + ["f10"], agent2)
    run(wb2)
    assert agent2.approved is True and "t" in wb2.always


def test_escape_stops_a_running_answer(env):
    store, _, _ = env
    agent = FakeAgent(store, wait_for_cancel=True)
    wb, canvas = make(env, list("go") + ["enter"] + idle(5) + ["esc"] + idle(15) + ["f10"], agent)
    run(wb)
    assert canvas.seen("Stopped")
    assert not wb.busy


def test_file_browser_and_viewer(env):
    _, _, ws = env
    ws.mkdir(parents=True, exist_ok=True)
    (ws / "notes.txt").write_text("hello\nworld\n", encoding="utf-8")
    wb, canvas = make(env, ["tab", "enter", "", "esc", "f10"])
    run(wb)
    assert canvas.seen("notes.txt")
    assert canvas.seen("1 │ hello")


def test_write_diff_is_confined_to_workspace(tmp_path):
    root = tmp_path.resolve()
    assert write_diff_lines({"path": "../evil", "content": "x"}, root) is None
    lines = write_diff_lines({"path": "n.txt", "content": "a\n"}, root)
    assert lines and "new file" in lines[0][0]


def test_workspace_panel_refreshes_when_a_tool_creates_a_file(env):
    # Regression: after a write tool completed, the left panel kept showing the stale
    # file list until the user pressed F5. The new file now appears immediately.
    _, _, ws = env
    ws.mkdir(parents=True, exist_ok=True)
    wb, _ = make(env, ["f10"])
    assert not any(p.name == "created.txt" for p in wb.entries)
    # Simulate the tool executor having written the file, then the activity event arriving.
    (ws / "created.txt").write_text("salut", encoding="utf-8")
    wb._activity({"type": "tool_start", "tool": "write_text_file",
                  "arguments": {"path": "created.txt", "content": "salut"}})
    wb._activity({"type": "tool", "tool": "write_text_file", "status": "completed"})
    assert any(p.name == "created.txt" for p in wb.entries)


def test_streaming_keeps_the_user_scroll_position(env):
    # Regression: _token reset self.scroll to 0 on every token, so pressing PgUp to read
    # earlier output while the model was replying snapped you back to the bottom instantly.
    _, _, ws = env
    ws.mkdir(parents=True, exist_ok=True)
    wb, _ = make(env, ["f10"])
    wb.scroll = 12  # the user scrolled up to read
    wb._token("more tokens arriving")
    assert wb.scroll == 12  # position preserved while streaming
    wb.scroll = 0  # back at the bottom
    wb._token("more tokens")
    assert wb.scroll == 0  # auto-follow still works at the bottom


def test_small_terminal_message(env):
    store, sid, ws = env
    canvas = FakeCanvas(["f10"], width=30, height=8)
    Workbench(canvas, FakeAgent(store), store, sid, ws, "m").run()
    assert canvas.seen("enlarge")


def test_chat_error_is_wrapped_fully_and_logged(env, tmp_path, monkeypatch):
    monkeypatch.setenv("GENESIS_HOME", str(tmp_path / "home"))
    store, _, _ = env

    class Boom:
        def chat(self, *a, **k):
            raise RuntimeError("connection refused while talking to llama-server on port 41234 " + "x" * 120 + " END")

    wb, canvas = make(env, list("hi") + ["enter"] + idle(30) + ["f10"], Boom())
    run(wb)
    assert canvas.seen("END")  # not truncated to one line
    assert canvas.seen("details:")
    assert "connection refused" in (tmp_path / "home" / "logs" / "workbench.log").read_text(encoding="utf-8")


def test_model_starts_in_the_background_and_label_updates(env):
    calls = []
    wb, canvas = make(env, idle(25) + ["f10"], on_model_ready=lambda: calls.append(1) or "native/real-model.gguf")
    run(wb)
    assert calls == [1] and wb.model_label == "native/real-model.gguf"
    assert canvas.seen("native/real-model.gguf")


def test_model_start_failure_shows_the_reason_and_is_retried_on_send(env):
    attempts = []

    def start():
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError("engine missing: run genesis provision")
        return "native/ok.gguf"

    wb, canvas = make(env, idle(20) + list("hi") + ["enter"] + idle(40) + ["f10"], on_model_ready=start)
    run(wb)
    assert len(attempts) == 2 and wb.model_label == "native/ok.gguf"
    assert wb.model_ok and canvas.seen("engine missing")
    assert canvas.seen("print(1)")  # the chat went through after the retry


def test_mouse_wheel_scrolls_the_chat(env):
    _, _, ws = env
    ws.mkdir(parents=True, exist_ok=True)
    wb, _ = make(env, ["f10"])
    wb.scroll = 0
    wb.handle("wheelup")
    assert wb.scroll == 3
    wb.handle("wheelup")
    assert wb.scroll == 6
    wb.handle("wheeldown")
    assert wb.scroll == 3
    wb.handle("wheeldown")
    wb.handle("wheeldown")
    assert wb.scroll == 0



def test_settings_command_opens_terminal_settings(env):
    wb, _ = make(env, [])
    wb.run_command("/settings")
    assert wb.modal["kind"] == "settings"
    assert wb.modal["page"] == "home"
    assert any("Models" in line for line, _ in wb.modal["lines"])


def test_setting_alias_opens_settings(env):
    wb, _ = make(env, [])
    wb.run_command("/setting")
    assert wb.modal["kind"] == "settings"


def test_settings_can_save_agent_autonomy(env, tmp_path, monkeypatch):
    from genesis_core.config import read_settings

    monkeypatch.setenv("GENESIS_HOME", str(tmp_path / "genesis-home"))
    wb, _ = make(env, [])
    wb.open_settings()
    wb.handle("down")  # Agent behaviour
    wb.handle("enter")
    assert wb.modal["page"] == "agent"
    wb.handle("down")  # Balanced
    wb.handle("enter")
    assert read_settings()["profile"]["autonomy"] == "balanced"


def test_settings_can_select_installed_native_model(env, tmp_path, monkeypatch):
    from genesis_core.config import read_settings
    from genesis_core.model_hub import models_dir

    monkeypatch.setenv("GENESIS_HOME", str(tmp_path / "genesis-home"))
    model_dir = models_dir()
    model_dir.mkdir(parents=True)
    model = model_dir / "tiny.gguf"
    model.write_bytes(b"GGUF" + b"x" * 32)
    wb, _ = make(env, [])
    wb.open_settings()
    wb.handle("enter")  # Models
    wb.handle("enter")  # First installed model
    assert read_settings()["native"]["file"] == "tiny.gguf"
    assert wb.modal is None



def test_v3_dashboard_renders_live_workspace_overview(env):
    wb, canvas = make(env, ["f2", "f10"])
    run(wb)
    assert wb.view == "dashboard"
    assert canvas.seen("MISSION CONTROL")
    assert canvas.seen("RECENT ACTIVITY")
    assert canvas.seen("QUICK ACTIONS")


def test_v3_number_navigation_opens_models_and_settings(env):
    wb, canvas = make(env, ["f6", "esc", "esc", "f7", "esc", "f10"])
    run(wb)
    assert canvas.seen("MODEL MANAGER")
    assert canvas.seen("GENESIS SETTINGS")


def test_v3_dashboard_and_chat_commands(env):
    wb, _ = make(env, [])
    wb.run_command("/dashboard")
    assert wb.view == "dashboard"
    wb.run_command("/chat")
    assert wb.view == "chat"
    wb.run_command("/files")
    assert wb.view == "files"



def test_v3_files_tab_opens_dedicated_project_explorer(env):
    _, _, ws = env
    ws.mkdir(parents=True, exist_ok=True)
    (ws / "readme.md").write_text("# hello", encoding="utf-8")
    wb, canvas = make(env, ["f4", "f10"])
    run(wb)
    assert wb.view == "files"
    assert canvas.seen("PROJECT EXPLORER")
    assert canvas.seen("readme.md")



def test_v3_copy_latest_reply_uses_terminal_clipboard(env, monkeypatch):
    import base64
    import genesis_core.workbench as workbench_module

    wb, _ = make(env, [])
    wb.messages = [
        {"role": "user", "content": "hello"},
        {"role": "assistant", "content": "Here is the answer."},
    ]
    written = []
    monkeypatch.setattr(workbench_module.os, "write", lambda fd, data: written.append((fd, data)) or len(data))
    wb.copy_latest_reply()
    assert written and written[0][0] == 1
    sequence = written[0][1].decode("ascii")
    encoded = sequence.removeprefix("\\x1b]52;c;").removesuffix("\\x07")
    assert base64.b64decode(encoded).decode("utf-8") == "Here is the answer."
