"""Full-screen terminal workbench for GENESIS CORE.

Uses curses' alternate screen so exiting restores the user's previous terminal.
The module keeps rendering helpers independent from curses for easy testing.
"""
from __future__ import annotations

try:
    import curses
except ImportError:  # pragma: no cover - Windows without a curses provider
    curses = None  # type: ignore[assignment]
import os
import textwrap
from pathlib import Path
from typing import Any, Callable


def visible_lines(messages: list[dict[str, Any]], width: int) -> list[str]:
    """Convert conversation messages into compact, wrapped workbench lines."""
    width = max(12, width)
    lines: list[str] = []
    for message in messages:
        role = str(message.get("role", "assistant")).upper()
        if role == "SYSTEM":
            continue
        prefix = "YOU" if role == "USER" else "GENESIS"
        lines.append(f"{prefix}")
        body = str(message.get("content", "")).replace("\r", "")
        for paragraph in body.splitlines() or [""]:
            wrapped = textwrap.wrap(paragraph, width=max(8, width - 2),
                                    replace_whitespace=False, drop_whitespace=True,
                                    break_long_words=True, break_on_hyphens=False)
            lines.extend("  " + part for part in (wrapped or [""]))
        lines.append("")
    return lines


def _safe_entries(workspace: Path, relative: Path) -> list[Path]:
    root = workspace.resolve()
    current = (root / relative).resolve()
    if current != root and root not in current.parents:
        return []
    if not current.is_dir():
        return []
    try:
        entries = []
        for item in current.iterdir():
            resolved = item.resolve()
            if resolved == root or root in resolved.parents:
                entries.append(item)
        return sorted(entries, key=lambda item: (not item.is_dir(), item.name.lower()))
    except OSError:
        return []


def run_workbench(
    agent: Any,
    store: Any,
    session_id: str,
    workspace: str | Path,
    model_label: str,
    on_model_ready: Callable[[], None] | None = None,
) -> bool:
    """Run the full-screen chat + workspace browser. Return False if unavailable."""
    import sys

    if curses is None or not sys.stdin.isatty() or not sys.stdout.isatty() or os.environ.get("TERM") == "dumb":
        return False

    root = Path(workspace).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    state: dict[str, Any] = {
        "messages": store.list_messages(session_id),
        "events": [],
        "draft": "",
        "focus": "input",
        "entries": _safe_entries(root, Path(".")),
        "selected": 0,
        "relative": Path("."),
        "scroll": 0,
        "busy": False,
        "error": "",
    }

    def _main(screen: Any) -> None:
        curses.curs_set(1)
        screen.keypad(True)
        try:
            curses.use_default_colors()
        except curses.error:
            pass

        def put(y: int, x: int, text: str, attr: int = 0, limit: int | None = None) -> None:
            height, width = screen.getmaxyx()
            if y < 0 or y >= height or x >= width:
                return
            available = max(0, width - x - 1)
            if limit is not None:
                available = min(available, limit)
            if available <= 0:
                return
            try:
                screen.addnstr(y, x, text.replace("\t", "    "), available, attr)
            except curses.error:
                pass

        def draw() -> None:
            screen.erase()
            height, width = screen.getmaxyx()
            if height < 12 or width < 56:
                put(0, 0, "GENESIS WORKBENCH needs at least 56x12 terminal cells.")
                put(2, 0, "Resize the terminal, or press q to return.")
                screen.refresh()
                return
            sidebar = max(20, min(30, width // 4))
            split = sidebar
            cyan = getattr(curses, "A_BOLD", 0)
            dim = getattr(curses, "A_DIM", 0)
            reverse = getattr(curses, "A_REVERSE", 0)
            put(0, 0, " GENESIS CORE ", cyan)
            put(0, 16, "WORKBENCH", dim)
            put(0, width - min(width - 1, len(model_label) + 8), f" {model_label} ", cyan)
            put(1, 0, "─" * (width - 1), dim)
            put(2, 1, "WORKSPACE", cyan)
            rel = "." if str(state["relative"]) == "." else str(state["relative"])
            put(3, 1, f"/{rel}"[:sidebar - 2], dim)
            for row in range(4, height - 5):
                index = row - 4
                entries = state["entries"]
                if index >= len(entries):
                    break
                item = entries[index]
                marker = "▸ " if item.is_dir() else "  "
                label = marker + item.name
                put(row, 1, label[:sidebar - 2], reverse if index == state["selected"] and state["focus"] == "files" else 0)
            for row in range(2, height - 4):
                put(row, split, "│", dim)
            put(height - 4, 1, "FILES  ↑↓ select · Enter open · Backspace up", dim)
            put(height - 3, 1, "TAB switch focus · F5 refresh · F1 help · F10 exit", dim)
            put(height - 2, 1, "─" * (width - 1), dim)
            put(height - 1, 0, "› " + state["draft"], reverse if state["focus"] == "input" else 0,
                width - 2)

            chat_x = split + 2
            chat_width = width - chat_x - 2
            chat_height = height - 7
            rendered = visible_lines(state["messages"], chat_width)
            if state["events"]:
                rendered.extend("• " + item for item in state["events"][-5:])
            if state["error"]:
                rendered.extend(["", "ERROR: " + state["error"]])
            if state["busy"]:
                rendered.append("")
                rendered.append("GENESIS is working…")
            max_scroll = max(0, len(rendered) - chat_height)
            state["scroll"] = min(max_scroll, max(0, state["scroll"]))
            visible = rendered[state["scroll"]:state["scroll"] + chat_height]
            for offset, line in enumerate(visible):
                put(2 + offset, chat_x, line, 0, chat_width)
            put(height - 4, chat_x, "CHAT  Type a task and press Enter", cyan)
            if state["focus"] == "input":
                try:
                    screen.move(height - 1, min(width - 2, 2 + len(state["draft"])))
                except curses.error:
                    pass
            screen.refresh()

        def notice(text: str) -> None:
            state["events"].append(text[:180])
            state["events"] = state["events"][-12:]

        def preview_file(path: Path) -> None:
            try:
                if path.stat().st_size > 128 * 1024:
                    notice(f"{path.name}: preview limited to 128 KB")
                    return
                text = path.read_text(encoding="utf-8")
                lines = text.splitlines()[:max(1, curses.LINES - 8)]
                notice(f"Preview {path.relative_to(root)} ({len(text)} chars)")
                state["events"].extend(f"{path.name}: {line}" for line in lines[:8])
                state["events"] = state["events"][-12:]
            except (OSError, UnicodeDecodeError, ValueError) as exc:
                notice(f"Cannot preview file: {exc}")

        def ask_approval(request: dict[str, Any]) -> bool:
            tool = str(request.get("tool", "tool"))
            args = request.get("arguments") or {}
            lines = [f"GENESIS requests permission to run: {tool}", "",
                     str(args)[:max(120, curses.COLS - 8)], "",
                     "Approve this exact action?  [y] yes   [n] no"]
            box_h = min(10, curses.LINES - 2)
            box_w = min(max(48, min(curses.COLS - 4, 84)), curses.COLS - 2)
            top = max(0, (curses.LINES - box_h) // 2)
            left = max(0, (curses.COLS - box_w) // 2)
            win = curses.newwin(box_h, box_w, top, left)
            win.keypad(True)
            win.box()
            for i, line in enumerate(lines[:box_h - 2], 1):
                try:
                    win.addnstr(i, 2, line, box_w - 4)
                except curses.error:
                    pass
            win.refresh()
            while True:
                key = win.getch()
                if key in (ord("y"), ord("Y")):
                    return True
                if key in (ord("n"), ord("N"), 27, ord("q")):
                    return False

        def send_message(content: str) -> None:
            state["messages"].append({"role": "user", "content": content})
            state["busy"] = True
            state["error"] = ""
            state["scroll"] = 10**6
            draw()

            def token(chunk: str) -> None:
                if not state["messages"] or state["messages"][-1].get("role") != "assistant":
                    state["messages"].append({"role": "assistant", "content": ""})
                state["messages"][-1]["content"] += chunk
                state["scroll"] = 10**6
                draw()

            def activity(event: dict[str, Any]) -> None:
                kind = event.get("type", "activity")
                if kind == "tool_start":
                    notice(f"Running {event.get('tool', 'tool')}…")
                else:
                    notice(str(event.get("summary") or event.get("message") or kind))
                draw()

            try:
                if on_model_ready:
                    on_model_ready()
                agent.chat(session_id, content, on_token=token, on_activity=activity,
                           on_approval=ask_approval)
                state["messages"] = store.list_messages(session_id)
            except Exception as exc:
                state["error"] = str(exc)[:240]
            finally:
                state["busy"] = False
                state["scroll"] = 10**6
                draw()

        notice("Ready · local-first · approvals enabled")
        screen.timeout(-1)  # blocking reads, whatever a previous curses screen configured
        draw()
        while True:
            try:
                key = screen.get_wch()
            except curses.error:
                continue  # no input yet (can happen after a resize)
            if key in (curses.KEY_F10, 17) or (key == ord("q") and state["focus"] != "input"):
                break
            if key == curses.KEY_F1:
                notice("Enter sends · Tab switches pane · F10 exits · q exits when focus is not input")
            elif key == curses.KEY_F5:
                state["entries"] = _safe_entries(root, state["relative"])
                state["selected"] = 0
                notice("Workspace refreshed")
            elif key == 9:
                state["focus"] = "files" if state["focus"] == "input" else "input"
            elif key in (curses.KEY_PPAGE, curses.KEY_NPAGE):
                state["scroll"] = max(0, state["scroll"] + (-8 if key == curses.KEY_PPAGE else 8))
            elif state["focus"] == "files":
                if key == curses.KEY_UP:
                    state["selected"] = max(0, state["selected"] - 1)
                elif key == curses.KEY_DOWN:
                    state["selected"] = min(max(0, len(state["entries"]) - 1), state["selected"] + 1)
                elif key in (curses.KEY_BACKSPACE, 127, 8):
                    if state["relative"] != Path("."):
                        state["relative"] = state["relative"].parent
                        state["entries"] = _safe_entries(root, state["relative"])
                        state["selected"] = 0
                elif key in (10, 13, curses.KEY_ENTER) and state["entries"]:
                    item = state["entries"][state["selected"]]
                    if item.is_dir():
                        state["relative"] = item.relative_to(root)
                        state["entries"] = _safe_entries(root, state["relative"])
                        state["selected"] = 0
                    else:
                        preview_file(item)
            else:
                if key in (10, 13, curses.KEY_ENTER):
                    message = state["draft"].strip()
                    state["draft"] = ""
                    if message.lower() in {"/quit", "/exit"}:
                        break
                    if message:
                        send_message(message)
                elif key in (curses.KEY_BACKSPACE, 127, 8):
                    state["draft"] = state["draft"][:-1]
                elif key == 27:
                    state["draft"] = ""
                elif key == curses.KEY_LEFT:
                    pass
                elif key == curses.KEY_UP:
                    state["scroll"] = max(0, state["scroll"] - 3)
                elif key == curses.KEY_DOWN:
                    state["scroll"] += 3
                elif ((isinstance(key, str) and key.isprintable()) or
                      (isinstance(key, int) and 32 <= key <= 126)) and len(state["draft"]) < 2000:
                    state["draft"] += key if isinstance(key, str) else chr(key)
            draw()

    try:
        curses.wrapper(_main)
        return True
    except KeyboardInterrupt:
        return True  # Ctrl+C simply leaves the workbench
    except (curses.error, OSError, AttributeError):
        return False
