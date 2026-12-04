"""Full-screen terminal workbench for GENESIS CORE.

Uses curses' alternate screen so exiting restores the user's previous terminal.
The module keeps rendering helpers independent from curses for easy testing.
"""
from __future__ import annotations

try:
    import curses
except ImportError:  # pragma: no cover - Windows without a curses provider
    curses = None  # type: ignore[assignment]
import textwrap
import base64
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any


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


# ---------------------------------------------------------------------------
# Workbench v2: chat + workspace on the shared Canvas, so it can be tested without a terminal.
# ---------------------------------------------------------------------------
import difflib
import json
import shutil
import subprocess
import threading
import time

from genesis_core.app import Canvas, G, wrap

COMMANDS = (
    ("/help", "Show keys and commands"),
    ("/new", "Start a new conversation"),
    ("/sessions", "Switch to an earlier conversation"),
    ("/files", "Focus the workspace files"),
    ("/copy", "Copy the last reply (/copy code: last code block)"),
    ("/paste", "Paste from the device clipboard"),
    ("/sidebar", "Show or hide the side panel"),
    ("/mouse", "Toggle wheel scrolling / mouse selection"),
    ("/dashboard", "Open the live dashboard"),
    ("/chat", "Return to the conversation"),
    ("/models", "Open the model manager"),
    ("/settings", "Open GENESIS settings"),
    ("/setting", "Open GENESIS settings"),
    ("/quit", "Leave the workbench"),
)
MAX_PREVIEW_BYTES = 256 * 1024
MAX_DRAFT = 100_000
SIDEBAR_MIN_WIDTH = 100
LOGO = (
    "█▀▀ █▀▀ █▄ █ █▀▀ █▀▀ █ █▀▀",
    "█▄█ ██▄ █ ▀█ ██▄ ▄▄█ █ ▄▄█",
)


def layout_draft(draft: str, cursor: int, width: int) -> tuple[list[str], int, int]:
    """Wrap the message being typed; return its rows and the cursor's (row, column)."""
    width = max(1, width)
    rows: list[str] = []
    at_row = at_col = 0
    start = 0
    for line in draft.split("\n"):
        chunks = [line[i:i + width] for i in range(0, len(line), width)] or [""]
        if start <= cursor <= start + len(line):
            offset = cursor - start
            if offset == len(line) and offset and offset % width == 0:
                chunks.append("")
            at_row, at_col = len(rows) + offset // width, offset % width
        rows.extend(chunks)
        start += len(line) + 1
    return rows, at_row, at_col


def last_code_block(text: str) -> str:
    """Body of the last fenced code block in ``text`` ('' when there is none)."""
    blocks: list[str] = []
    current: list[str] | None = None
    for line in text.replace("\r", "").split("\n"):
        if line.strip().startswith("```"):
            if current is None:
                current = []
            else:
                blocks.append("\n".join(current))
                current = None
        elif current is not None:
            current.append(line)
    return blocks[-1] if blocks else ""


def _clipboard_command(action: str) -> list[str] | None:
    """The device clipboard tool for ``action`` ('copy' or 'paste'), if one is usable."""
    if shutil.which(f"termux-clipboard-{'set' if action == 'copy' else 'get'}"):
        return [f"termux-clipboard-{'set' if action == 'copy' else 'get'}"]
    if shutil.which("pbcopy"):
        return ["pbcopy" if action == "copy" else "pbpaste"]
    if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-copy"):
        return ["wl-copy"] if action == "copy" else ["wl-paste", "--no-newline"]
    if os.environ.get("DISPLAY") and shutil.which("xclip"):
        return ["xclip", "-selection", "clipboard", "-i" if action == "copy" else "-o"]
    return None


class Cancelled(Exception):
    """Raised inside a streaming callback when the user presses Esc."""


def styled_lines(messages: list[dict[str, Any]], width: int, live: str | None = None) -> list[tuple[str, str]]:
    """Messages as (text, style) lines: light markdown, fenced code, notes and warnings."""
    width = max(16, width)
    out: list[tuple[str, str]] = []
    items = [m for m in messages if str(m.get("role", "")).lower() != "system"]
    if live is not None:
        items = items + [{"role": "assistant", "content": live}]
    for message in items:
        user = str(message.get("role", "")).lower() == "user"
        bar = "┃ " if user else "  "
        out.append((bar + "you" if user else f"{G['dot']} genesis", "accent" if user else "title"))
        in_code = False
        for raw in str(message.get("content", "")).replace("\r", "").split("\n"):
            stripped = raw.strip()
            if stripped.startswith("```"):
                in_code = not in_code
                label = stripped[3:].strip()
                out.append(("  " + ("┌ " + label if in_code and label else "┌" if in_code else "└"), "dim"))
                continue
            if in_code:
                for part in textwrap.wrap(raw, width - 6, replace_whitespace=False, drop_whitespace=False,
                                          break_long_words=True) or [""]:
                    out.append(("    " + part, "code"))
                continue
            style = "plain"
            text = raw
            if stripped.startswith("#"):
                text, style = stripped.lstrip("#").strip(), "title"
            elif stripped.startswith(("Warning:", "Note:", "⚠")):
                style = "warn"
            elif stripped.startswith(("- ", "* ")):
                text = "• " + stripped[2:]
            for part in textwrap.wrap(text, width - 2, break_long_words=True, break_on_hyphens=False) or [""]:
                out.append((bar + part, style))
        out.append(("", "plain"))
    return out


def write_diff_lines(arguments: dict[str, Any], root: Path) -> list[tuple[str, str]] | None:
    """Diff lines for a file-writing tool call, confined to the workspace."""
    path_arg = arguments.get("path")
    new = arguments.get("content", arguments.get("text"))
    if not isinstance(path_arg, str) or not isinstance(new, str):
        return None
    target = (root / path_arg).resolve()
    if target != root and root not in target.parents:
        return None
    try:
        old = target.read_text(encoding="utf-8") if target.is_file() else ""
    except (OSError, UnicodeDecodeError):
        return None
    lines: list[tuple[str, str]] = [(f"{path_arg}  ({'new file' if not target.is_file() else 'modified'})", "title")]
    for line in difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm="", n=2):
        if line.startswith(("---", "+++")):
            continue
        lines.append((line, "ok" if line.startswith("+") else "err" if line.startswith("-")
                      else "accent" if line.startswith("@@") else "dim"))
    if len(lines) == 1:
        lines.append(("No changes.", "dim"))
    return lines


class Workbench:
    """Full-screen chat with a workspace browser, approvals with diffs, and a Stop key."""

    def __init__(self, canvas: Canvas, agent: Any, store: Any, session_id: str, workspace: str | Path,
                 model_label: str, on_model_ready: Callable[[], None] | None = None,
                 autonomy: str = "careful", clock: Callable[[], float] = time.monotonic) -> None:
        self.c = canvas
        self.agent, self.store, self.session_id = agent, store, session_id
        self.root = Path(workspace).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.model_label, self.on_model_ready, self.autonomy, self.clock = model_label, on_model_ready, autonomy, clock
        self.lock = threading.Lock()
        self.messages = store.list_messages(session_id)
        self.draft, self.cursor = "", 0
        self.history: list[str] = []
        self.history_index: int | None = None
        self.focus = "input"
        self.view = "chat"
        self.relative = Path(".")
        self.entries = _safe_entries(self.root, self.relative)
        self.selected = 0
        self.scroll = 0  # lines up from the bottom
        self.live: str | None = None
        self.events: list[dict[str, Any]] = []
        self.busy = False
        self.cancel = threading.Event()
        self.mood, self.mood_until = "idle", 0.0
        self.toast_text, self.toast_until = "", 0.0
        self.error = ""
        self.tick = 0
        self.modal: dict[str, Any] | None = None
        self.always: set[str] = set()
        self.slash_index = 0
        self.sidebar = True
        self.mouse = True
        self.quit = False
        self.starting = False
        self.model_ok = on_model_ready is None
        self.model_lock = threading.Lock()
        self._approval_event = threading.Event()
        self._approval_result = False

    # ------------------------------------------------------------- state helpers
    def toast(self, text: str, seconds: float = 3.0) -> None:
        self.toast_text, self.toast_until = text, self.clock() + seconds

    def set_mood(self, mood: str, seconds: float = 0.0) -> None:
        self.mood = mood
        self.mood_until = self.clock() + seconds if seconds else 0.0

    def current_mood(self) -> str:
        if self.mood_until and self.clock() > self.mood_until:
            self.mood, self.mood_until = "idle", 0.0
        return self.mood

    # ------------------------------------------------------------- drawing
    def draw(self) -> None:
        """Render a quiet, conversation-first screen that also fits a phone."""
        c = self.c
        height, width = c.size()
        c.clear()
        if height < 12 or width < 32:
            c.put(0, 0, "◆ GENESIS", "accent")
            c.put(2, 0, "Please enlarge"[:width], "warn")
            c.put(3, 0, "the terminal (32x12).", "warn")
            c.put(5, 0, f"Now: {width}x{height}", "dim")
            c.refresh()
            return

        self.tick += 1
        side = 30 if self.sidebar and self.view == "chat" and width >= SIDEBAR_MIN_WIDTH else 0
        main = width - side
        home = (self.view == "chat" and not self.messages and not self.busy
                and self.live is None and not self.error)
        if home:
            self._draw_home(main, height)
        else:
            self._draw_header(main)
            if self.view == "dashboard":
                self._draw_dashboard(2, width - 2, height)
            elif self.view == "files":
                self._draw_files_view(2, width - 2, height)
            else:
                box = self._input_height(main - 4, height)
                top = height - 1 - box
                self._draw_chat(1, main - 1, top)
                self._draw_input(2, top, main - 4, box)
        if side:
            self._draw_sidebar(main, side, height)
        self._draw_status(width, height)
        if self.modal:
            self._draw_modal(width, height)
        c.refresh()

    def _title(self) -> str:
        return (self.store.get_session(self.session_id) or {}).get("title", "New conversation")

    def _draw_header(self, width: int) -> None:
        c = self.c
        glyph, label, style = self._mood_view(self.current_mood())
        status = f"{glyph} {label}"[: max(0, width - 14)]
        c.put(0, 2, "◆ " + self._title()[: max(0, width - len(status) - 8)], "title")
        c.put(0, max(2, width - len(status) - 2), status, style)
        c.put(1, 1, "─" * (width - 2), "dim")

    def _draw_home(self, width: int, height: int) -> None:
        """Start screen: logo and message box in the middle."""
        from genesis_core.app import UTF8, draw_orb

        c = self.c
        box_w = min(width - 4, 74)
        box = self._input_height(box_w, height)
        logo = LOGO if UTF8 else ("G E N E S I S",)
        orb = height >= 24
        block = (5 if orb else 0) + len(logo) + 3 + box + 2
        top = max(0, (height - 1 - block) // 2)

        def centred(row: int, text: str, style: str) -> None:
            c.put(row, max(0, (width - len(text)) // 2), text[:width], style)

        if orb:
            draw_orb(c, top, width // 2, self.tick // 2, "idle")
            top += 5
        for index, line in enumerate(logo):
            centred(top + index, line, "accent")
        top += len(logo) + 1
        centred(top, "What are we working on?", "title")
        top += 2
        self._draw_input((width - box_w) // 2, top, box_w, box)
        below = top + box + 1
        if below < height - 1 and not self.draft:
            centred(below, "/ commands   Tab files   F1 help", "dim")
        if self.toast_text and self.clock() < self.toast_until and below + 1 < height - 1:
            centred(below + 1, self.toast_text, "warn")

    def _draw_sidebar(self, left: int, width: int, height: int) -> None:
        c = self.c
        for y in range(height - 1):
            c.put(y, left, "│", "dim")
        x, room = left + 2, width - 3
        c.put(0, x, "SESSION", "accent")
        c.put(1, x, self._title()[:room], "plain")
        c.put(3, x, "MODEL", "accent")
        c.put(4, x, self.model_label[:room], "plain")
        c.put(5, x, f"autonomy: {self.autonomy}"[:room], "dim")
        rel = "/" if str(self.relative) == "." else f"/{self.relative}"
        c.put(7, x, f"FILES {rel}"[:room], "accent")
        rows = max(1, height - 10)
        start = max(0, min(self.selected - rows + 1, max(0, len(self.entries) - rows)))
        if not self.entries:
            c.put(8, x, "No files yet", "dim")
        for row, index in enumerate(range(start, min(len(self.entries), start + rows))):
            item = self.entries[index]
            name = (("▸ " if item.is_dir() else "  ") + item.name)[:room]
            active = index == self.selected and self.focus == "files"
            c.put(8 + row, x, name.ljust(room) if active else name, "sel" if active else "plain")

    def _draw_status(self, width: int, height: int) -> None:
        c = self.c
        left = f" {self.root.name}"
        if self.busy:
            hint = "Esc stop"
        elif self.view == "files":
            hint = "Enter open · Esc back"
        elif self.view == "dashboard":
            hint = "/chat back · F10 exit"
        else:
            hint = "Ctrl+Y copy · F10 exit" if self.messages else "F10 exit"
        c.put(height - 1, 0, left[: max(0, width - len(hint) - 3)], "dim")
        c.put(height - 1, max(0, width - len(hint) - 2), hint[: width - 1], "dim")

    def _draw_files_view(self, left: int, right: int, height: int) -> None:
        """Dedicated project browser view with safe, workspace-confined navigation."""
        c = self.c
        width = max(20, right - left)
        rel = "/" if str(self.relative) == "." else f"/{self.relative}"
        c.put(5, left, "PROJECT EXPLORER", "accent")
        c.put(6, left, f"WORKSPACE  {self.root}"[:width], "dim")
        c.put(7, left, f"PATH  {rel}"[:width], "title")
        c.put(9, left, ("NAME".ljust(max(12, width - 22)) + " TYPE           SIZE")[:width], "dim")
        c.put(10, left, "─" * width, "dim")
        rows = max(1, height - 14)
        start = max(0, min(self.selected - rows + 1, max(0, len(self.entries) - rows)))
        if not self.entries:
            c.put(12, left + 2, "This folder is empty.", "dim")
        for row, index in enumerate(range(start, min(len(self.entries), start + rows))):
            item = self.entries[index]
            is_dir = item.is_dir()
            kind = "DIRECTORY" if is_dir else "FILE"
            try:
                size = "—" if is_dir else f"{item.stat().st_size:,} B"
            except OSError:
                size = "?"
            name = ("▸ " if is_dir else "  ") + item.name
            line = f"{name[:max(12, width - 22)]:<{max(12, width - 22)}} {kind:<10} {size:>8}"
            c.put(11 + row, left, line[:width], "sel" if index == self.selected else "plain")
        c.put(height - 2, left, "Enter open · Backspace parent · F5"[:width], "dim")

    def _draw_dashboard(self, left: int, right: int, height: int) -> None:
        """Compact live overview built only from state already held by the workbench."""
        c = self.c
        width = max(24, right - left)
        c.put(5, left, "MISSION CONTROL", "accent")
        c.put(6, left, "A live snapshot of your GENESIS workspace", "dim")

        message_count = len([m for m in self.messages if m.get("role") != "system"])
        file_count = len(self.entries)
        tool_count = len(self.events)
        cards = [
            ("AGENT", "RUNNING" if self.busy else "READY", self.model_label),
            ("CONVERSATION", str(message_count), "messages in this session"),
            ("WORKSPACE", str(file_count), "items in current folder"),
            ("TOOLS", str(tool_count), "recent tool events"),
        ]
        gap = 2
        columns = 4 if width >= 76 else 2
        card_w = max(12, (width - gap * (columns - 1)) // columns)
        for index, (heading, value, detail) in enumerate(cards):
            x = left + (index % columns) * (card_w + gap)
            y = 8 + (index // columns) * 5
            c.put(y, x, "┌" + "─" * (card_w - 2) + "┐", "dim")
            for row, (text, style) in enumerate(((heading, "accent"), (value, "title"), (detail, "dim")), 1):
                c.put(y + row, x, "│ " + text[:card_w - 4].ljust(card_w - 4) + " │", style)
            c.put(y + 4, x, "└" + "─" * (card_w - 2) + "┘", "dim")

        lower_y = 8 + ((len(cards) - 1) // columns + 1) * 5 + 1
        c.put(lower_y, left, "RECENT ACTIVITY", "accent")
        recent = self.events[-5:]
        if lower_y + 2 >= height - 1:
            return
        if recent:
            recent = recent[-max(1, height - lower_y - 3):]
            for i, event in enumerate(reversed(recent)):
                mark, st = {"running": (G["spin"][self.tick % len(G["spin"])], "accent"),
                            "ok": (G["check"], "ok"), "failed": (G["cross"], "err")}.get(
                                event.get("status"), (G["skip"], "dim"))
                elapsed = f"  {event['took']:.1f}s" if event.get("took") else ""
                c.put(lower_y + 2 + i, left, f"{mark} {event.get('tool', 'tool')}{elapsed}"[:width], st)
        else:
            c.put(lower_y + 2, left, "No tool activity yet."[:width], "dim")

        if lower_y + 12 >= height - 1:
            return  # short screen: the commands stay reachable with "/"
        c.put(lower_y + 8, left, "QUICK ACTIONS", "accent")
        actions = [("F3", "Open conversation"), ("F4", "Browse project files"),
                   ("F6", "Manage local models"), ("F7", "Configure GENESIS")]
        for i, (key, action) in enumerate(actions):
            col = i % 2
            row = i // 2
            x = left + col * max(24, width // 2)
            c.put(lower_y + 10 + row, x, f"[{key}] {action}"[:max(12, width // 2 - 2)], "plain")

    def _mood_view(self, mood: str) -> tuple[str, str, str]:
        spin = G["spin"][self.tick % len(G["spin"])]
        if self.modal and self.modal.get("kind") == "approval":
            return "!", "needs your approval", "warn"
        if self.starting:
            return spin, "starting your model", "accent"
        if self.busy:
            running = next((e for e in reversed(self.events) if e["status"] == "running"), None)
            if running:
                return spin, f"running {running['tool']}", "accent"
            return spin, "thinking", "accent"
        return {"happy": (G["check"], "done", "ok"), "error": (G["cross"], "error", "err"),
                "stopped": (G["skip"], "stopped", "warn")}.get(mood, (G["dot"], "ready", "ok"))

    def _draw_files(self, panel: int, height: int) -> None:
        """Legacy entry point retained for integrations; draw() owns the sidebar."""
        return

    def _draw_chat(self, left: int, right: int, bottom: int) -> None:
        c = self.c
        area_w = right - left - 1
        first = 2
        area_h = max(1, bottom - first - 1)
        with self.lock:
            lines = styled_lines(self.messages, area_w, self.live)
            if self.events:
                for event in self.events[-6:]:
                    mark, st = {"running": (G["spin"][self.tick % len(G["spin"])], "accent"), "ok": (G["check"], "ok"),
                                "failed": (G["cross"], "err")}.get(event["status"], (G["skip"], "dim"))
                    took = f"  {event['took']:.1f}s" if event.get("took") else ""
                    lines.append((f"  {mark} {event['tool']}{took}", st))
            if self.error:
                lines.append(("", "plain"))
                lines.extend(("  " + part, "err") for part in wrap(self.error, max(10, area_w - 2)))
            if self.busy and self.live is None and not self.events:
                lines.append(("  " + G["spin"][self.tick % len(G["spin"])] + " thinking…", "accent"))
        max_scroll = max(0, len(lines) - area_h)
        self.scroll = min(max_scroll, max(0, self.scroll))
        end = len(lines) - self.scroll
        for offset, (text, style) in enumerate(lines[max(0, end - area_h):end]):
            c.put(first + offset, left, text[:area_w], style)
        if self.toast_text and self.clock() < self.toast_until:
            note = f" {self.toast_text} "[:area_w]
            c.put(bottom - 1, max(0, right - len(note) - 1), note, "warn")
        elif self.scroll:
            c.put(bottom - 1, max(0, right - 9), "↓ PgDn", "dim")

    def _input_height(self, width: int, height: int) -> int:
        """Rows of the message box: it grows with the text, up to a third of the screen."""
        rows = layout_draft(self.draft, self.cursor, width - 5)[0]
        return min(len(rows), max(1, min(8, height // 3))) + 3

    def _draw_input(self, left: int, top: int, width: int, box: int) -> None:
        c = self.c
        text_w = width - 5
        rows, cursor_row, cursor_col = layout_draft(self.draft, self.cursor, text_w)
        visible = box - 3
        offset = max(0, min(cursor_row - visible + 1, len(rows) - visible))
        for y in range(box):
            c.put(top + y, left, "┃", "accent")
            c.put(top + y, left + 1, " " * (width - 1), "panel")
        if not self.draft:
            c.put(top + 1, left + 3, "Ask anything…"[:text_w], "panel_dim")
        for index, text in enumerate(rows[offset:offset + visible]):
            c.put(top + 1 + index, left + 3, text, "panel")
        if self.focus == "input" and not self.modal and (self.tick // 5) % 2 == 0:
            under = (rows[cursor_row] + " ")[cursor_col]
            if self.draft or under != " ":
                c.put(top + 1 + cursor_row - offset, left + 3 + cursor_col, under, "sel")
            else:
                c.put(top + 1, left + 2, "▏", "panel_accent")
        mode = self.autonomy.capitalize()
        c.put(top + box - 1, left + 3, mode, "panel_accent")
        c.put(top + box - 1, left + 4 + len(mode), f"· {self.model_label}"[: max(0, width - len(mode) - 6)], "panel_dim")
        if len(rows) > visible:
            count = f"{len(rows)} lines"
            c.put(top, left + width - len(count) - 2, count, "panel_dim")
        if self.draft.startswith("/") and "\n" not in self.draft and self.focus == "input":
            matches = self._slash_matches()
            if matches:
                room = max(1, min(len(matches), top - 1, 8))
                chosen = self.slash_index % len(matches)
                start = max(0, min(chosen - room + 1, len(matches) - room))
                for row, (name, desc) in enumerate(matches[start:start + room]):
                    text = f" {name:<11} {desc}"[:width].ljust(width)
                    c.put(top - room + row, left, text, "sel" if start + row == chosen else "panel")

    def _slash_matches(self) -> list[tuple[str, str]]:
        word = self.draft.split(" ")[0].lower()
        return [item for item in COMMANDS if item[0].startswith(word)]

    # ------------------------------------------------------------- modals
    def _draw_modal(self, width: int, height: int) -> None:
        c = self.c
        modal = self.modal or {}
        box_w = min(width - 2 if width < 60 else width - 4, 92)
        box_h = min(height - 4, 26)
        left, top = (width - box_w) // 2, (height - box_h) // 2
        for y in range(box_h):
            c.put(top + y, left, " " * box_w, "plain")
        c.put(top, left, "┌" + "─" * (box_w - 2) + "┐", "accent")
        c.put(top + box_h - 1, left, "└" + "─" * (box_w - 2) + "┘", "accent")
        for y in range(1, box_h - 1):
            c.put(top + y, left, "│", "accent")
            c.put(top + y, left + box_w - 1, "│", "accent")
        if modal.get("kind") == "model_download":
            from genesis_core.model_hub import format_size
            total, done = modal.get("total", 0), modal.get("done", 0)
            bar_w = max(8, box_w - 18)
            ratio = min(1.0, done / total) if total else 0.0
            filled = int(bar_w * ratio)
            bar = "█" * filled + "░" * (bar_w - filled)
            lines = [(modal.get("status", "Downloading…"), "title"),
                     ("", "plain"), (f"[{bar}] {ratio * 100:5.1f}%", "accent"),
                     (f"{format_size(done)} / {format_size(total)}", "dim")]
            if modal.get("error"):
                lines += [(modal["error"][:box_w - 5], "warn")]
        else:
            lines: list[tuple[str, str]] = modal.get("lines", [])
        body_h = box_h - 5
        room = box_w - 4
        rows: list[tuple[str, str]] = []
        chosen: int | None = None
        for text, style in lines:  # wrap instead of cutting: narrow screens must show it all
            indent = " " * min(len(text) - len(text.lstrip(" ")), room // 2)
            parts = textwrap.wrap(text, room, subsequent_indent=indent + "  ", replace_whitespace=False,
                                  drop_whitespace=True) if len(text) > room else [text]
            if style == "sel" and chosen is None:
                chosen = len(rows)
            rows.extend((part, style) for part in (parts or [""]))
        lines = rows
        scroll = modal.get("scroll", 0)
        if chosen is not None and modal.get("kind") in {"settings", "sessions"}:
            scroll = max(0, chosen - body_h + 2)  # keep the highlighted entry in view
        scroll = max(0, min(scroll, max(0, len(lines) - body_h)))
        modal["scroll"] = scroll
        c.put(top + 1, left + 2, modal.get("title", "")[: box_w - 4], "title")
        for offset, (text, style) in enumerate(lines[scroll:scroll + body_h]):
            c.put(top + 3 + offset, left + 2, text[: box_w - 4], style)
        c.put(top + box_h - 2, left + 2, modal.get("hint", "")[: box_w - 4], "dim")
        if len(lines) > body_h:
            c.put(top + 1, left + box_w - 12, f"{scroll + 1}-{min(len(lines), scroll + body_h)}/{len(lines)}", "dim")

    def open_help(self) -> None:
        keys = [("Enter", "send"), ("\\ then Enter", "new line in the message"), ("Esc", "stop GENESIS / clear the draft"),
                ("Alt+Enter", "new line too"), ("Tab", "switch between chat and files"),
                ("Ctrl+B", "side panel"), ("Ctrl+P", "command list"), ("Ctrl+Y", "copy the last reply"), ("PgUp / PgDn", "scroll the chat"),
                ("↑ ↓", "message history (input) or file list"), ("F5", "refresh files"), ("F10", "leave")]
        lines = [(f"{key:<16}{what}", "plain") for key, what in keys] + [("", "plain")]
        lines += [(f"{name:<12}{desc}", "plain") for name, desc in COMMANDS]
        self.modal = {"kind": "help", "title": "Keys and commands", "lines": lines, "hint": "Esc close"}

    def open_settings(self) -> None:
        """Open the persistent terminal settings centre."""
        self.modal = {"kind": "settings", "page": "home", "selected": 0,
                      "hint": "↑↓ navigate · Enter open · Esc close"}
        self._refresh_settings_modal()

    def _refresh_settings_modal(self) -> None:
        modal = self.modal
        if not modal or modal.get("kind") != "settings":
            return
        from genesis_core import model_hub
        from genesis_core.config import get_search_settings, read_settings
        page = modal.get("page", "home")
        selected = modal.get("selected", 0)
        if page == "home":
            items = [
                ("models", "Models", "Install, select and remove local GGUF models"),
                ("agent", "Agent behaviour", "Autonomy and approval preferences"),
                ("research", "Research provider", "Offline, SearXNG or Brave search"),
                ("system", "System information", "Workspace, config and runtime paths"),
            ]
            modal["title"] = "GENESIS SETTINGS"
            modal["hint"] = "↑↓ navigate · Enter open · Esc close"
            modal["lines"] = [(("› " if i == selected else "  ") + name, "sel" if i == selected else "title")
                              for i, (_, name, _) in enumerate(items)]
            modal["lines"] += [("", "plain"), (items[selected][2] if items else "", "dim")]
            modal["items"] = items
        elif page == "models":
            installed = model_hub.installed_models()
            saved = read_settings()
            native_file = (saved.get("native") or {}).get("file")
            items = [("installed", path) for path in installed] + [("catalog", model) for model in model_hub.CATALOG]
            lines = [("INSTALLED MODELS", "accent")]
            if installed:
                for path in installed:
                    active = "  · PRIMARY" if path.name == native_file else ""
                    lines.append((f"{'› ' if len(lines)-1 == selected else '  '}{path.name}{active}", "sel" if len(lines)-1 == selected else "plain"))
            else:
                lines.append(("  No downloaded GGUF models yet", "dim"))
            lines += [("", "plain"), ("MODEL CATALOGUE  ·  Hugging Face", "accent")]
            catalog_offset = len(lines)
            for model in model_hub.CATALOG:
                idx = len(items) - len(model_hub.CATALOG) + (len(lines) - catalog_offset)
                lines.append((f"{'› ' if idx == selected else '  '}↓ {model.title}  ·  {model_hub.format_size(model.size_gb * model_hub.GB)}", "sel" if idx == selected else "plain"))
            modal["title"] = "MODEL MANAGER"
            modal["hint"] = "↑↓ choose · Enter select/download · D remove · Esc back"
            modal["lines"] = lines
            modal["items"] = items
        elif page == "agent":
            from genesis_core.setup_core import AUTONOMY
            current = (read_settings().get("profile") or {}).get("autonomy", "careful")
            items = [(key, label, description) for key, label, description in AUTONOMY]
            modal["title"] = "AGENT BEHAVIOUR"
            modal["hint"] = "↑↓ choose · Enter save · Esc back"
            modal["lines"] = [(f"{'› ' if i == selected else '  '}{label}{'  · CURRENT' if key == current else ''}", "sel" if i == selected else "plain")
                              for i, (key, label, _) in enumerate(items)]
            modal["lines"] += [("", "plain"), (items[selected][2] if items else "", "dim")]
            modal["items"] = items
        elif page == "research":
            from genesis_core.config import get_search_settings
            current = get_search_settings()["provider"]
            items = [("offline", "Offline only"), ("duckduckgo", "DuckDuckGo (no setup)"), ("searxng", "SearXNG"), ("brave", "Brave Search")]
            modal["title"] = "RESEARCH PROVIDER"
            modal["hint"] = "↑↓ choose · Enter save · Esc back"
            modal["lines"] = [(f"{'› ' if i == selected else '  '}{label}{'  · CURRENT' if key == current else ''}", "sel" if i == selected else "plain")
                              for i, (key, label) in enumerate(items)]
            modal["lines"] += [("", "plain"), ("SearXNG URL is retained from the existing configuration.", "dim")]
            modal["items"] = items
        elif page == "system":
            from genesis_core.config import settings_path
            from genesis_core.model_hub import models_dir
            modal["title"] = "SYSTEM INFORMATION"
            modal["hint"] = "Esc back"
            modal["lines"] = [
                ("WORKSPACE", "accent"), (str(self.root), "plain"), ("", "plain"),
                ("SETTINGS", "accent"), (str(settings_path()), "plain"), ("", "plain"),
                ("MODEL STORAGE", "accent"), (str(models_dir()), "plain"),
                ("", "plain"), ("Changes to the active model may require a restart.", "dim"),
            ]
            modal["items"] = []

    def _start_model_download(self, model: Any) -> None:
        from genesis_core import model_hub

        cancel = threading.Event()
        modal = {"kind": "model_download", "title": "DOWNLOADING MODEL", "model": model,
                 "done": 0, "total": 0, "status": "Downloading…", "error": "", "cancel": cancel,
                 "hint": "Esc cancel · partial download can be resumed"}
        self.modal = modal

        class DownloadCancelled(Exception):
            pass

        def worker() -> None:
            try:
                def progress(done: int, total: int) -> None:
                    if cancel.is_set():
                        raise DownloadCancelled()
                    modal["done"], modal["total"] = done, total
                path = model_hub.download(model, progress=progress)
                modal["status"] = f"Installed: {path.name}"
            except DownloadCancelled:
                modal["status"] = "Cancelled · partial file kept for resume"
            except Exception as exc:
                modal["error"] = str(exc)
                modal["status"] = "Download failed"
            modal["finished"] = True

        threading.Thread(target=worker, daemon=True).start()

    def open_viewer(self, path: Path) -> None:
        try:
            if path.stat().st_size > MAX_PREVIEW_BYTES:
                self.toast(f"{path.name} is larger than 256 KB")
                return
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            self.toast(f"{path.name} is not a text file")
            return
        rows = text.splitlines() or [""]
        digits = len(str(len(rows)))
        lines = [(f"{i:>{digits}} │ {row}", "plain") for i, row in enumerate(rows, 1)]
        self.modal = {"kind": "viewer", "title": str(path.relative_to(self.root)), "lines": lines,
                      "hint": "↑↓ PgUp PgDn scroll · Esc close"}

    def open_sessions(self) -> None:
        sessions = self.store.list_sessions(limit=20)
        if not sessions:
            self.toast("No earlier conversations")
            return
        self.modal = {"kind": "sessions", "title": "Conversations", "items": sessions, "selected": 0,
                      "lines": [(f"{s['title']}", "plain") for s in sessions], "hint": "↑↓ choose · Enter open · Esc close"}

    # ------------------------------------------------------------- agent callbacks (worker thread)
    def _token(self, chunk: str) -> None:
        if self.cancel.is_set():
            raise Cancelled()
        with self.lock:
            self.live = (self.live or "") + chunk
        # Only follow new output when the user is already at the bottom. If they scrolled
        # up to read earlier output, keep their position instead of yanking them back down
        # on every token (which made PgUp/PgDn feel broken while the model was replying).

    def _activity(self, event: dict[str, Any]) -> None:
        kind = event.get("type")
        with self.lock:
            if kind == "tool_start":
                self.events.append({"tool": event.get("tool", "tool"), "status": "running", "t0": self.clock()})
            elif kind == "tool":
                self._finish_event(event.get("tool"), "ok" if event.get("status") == "completed" else "failed")
                if event.get("status") == "completed":
                    # A tool may have created or changed files in the workspace; refresh the
                    # browser so they appear immediately instead of waiting for a manual F5.
                    self.entries = _safe_entries(self.root, self.relative)
            elif kind in {"tool_error", "tool_denied"}:
                self._finish_event(event.get("tool"), "failed")

    def _finish_event(self, tool: str | None, status: str) -> None:
        for event in reversed(self.events):
            if event["status"] == "running" and (tool is None or event["tool"] == tool):
                event["status"] = status
                event["took"] = self.clock() - event["t0"]
                return

    def _approval(self, request: dict[str, Any]) -> bool:
        tool = str(request.get("tool", "tool"))
        if tool in self.always:
            return True
        arguments = request.get("arguments") or {}
        lines = write_diff_lines(arguments, self.root)
        if lines is None:
            try:
                rendered = json.dumps(arguments, indent=2, ensure_ascii=False)
            except (TypeError, ValueError):
                rendered = str(arguments)
            lines = [(row, "plain") for row in rendered.splitlines()]
        reason = str(request.get("reason") or "")
        header = [(f"Reason: {reason}", "dim"), ("", "plain")] if reason else []
        self._approval_event.clear()
        self._approval_result = False
        self.modal = {"kind": "approval", "title": f"GENESIS wants to run {tool}", "lines": header + lines,
                      "scroll": 0, "tool": tool,
                      "hint": "y approve · n reject · a always allow this tool this session · ↑↓ scroll"}
        while not self._approval_event.wait(0.1):
            if self.cancel.is_set():
                self.modal = None
                return False
        return self._approval_result

    def ensure_model(self) -> None:
        """Start the model (and its engine) once; errors are raised so the user sees the real reason."""
        if self.model_ok:
            return
        with self.model_lock:
            if self.model_ok:
                return
            self.starting = True
            try:
                label = self.on_model_ready() if self.on_model_ready else None
                if isinstance(label, str) and label:
                    self.model_label = label
                self.model_ok = True
                self.error = ""
            finally:
                self.starting = False

    def _warm_up(self) -> None:
        """Start the model in the background as soon as the workbench opens."""
        try:
            self.ensure_model()
        except Exception as exc:
            self.error = f"{type(exc).__name__}: {str(exc)[:600]}" + self._log_error(exc)
            self.set_mood("error", 6.0)

    def _chat(self, content: str) -> None:
        try:
            self.ensure_model()
            self.agent.chat(self.session_id, content, on_token=self._token, on_activity=self._activity,
                            on_approval=self._approval)
            self.set_mood("happy", 3.0)
        except Cancelled:
            self.set_mood("stopped", 3.0)
            self.toast("Stopped")
        except Exception as exc:
            self.error = f"{type(exc).__name__}: {str(exc)[:600]}" if str(exc) else type(exc).__name__
            self.error += self._log_error(exc)
            self.set_mood("error", 6.0)
        finally:
            with self.lock:
                self.messages = self.store.list_messages(self.session_id)
                if self.error and not any(m.get("role") == "user" and m.get("content") == content for m in self.messages[-2:]):
                    # the agent failed before saving the question: keep it on screen next to the error
                    self.messages = self.messages + [{"role": "user", "content": content}]
                self.live = None
                self.busy = False
                if self.modal and self.modal.get("kind") == "approval":
                    self.modal = None
            self.scroll = 0

    def _log_error(self, exc: Exception) -> str:
        """Keep the full traceback on disk and say where; failures here must never hide the error."""
        import traceback

        try:
            from genesis_core.native_runtime import log_dir

            path = log_dir() / "workbench.log"
            with path.open("a", encoding="utf-8") as handle:
                handle.write(time.strftime("%Y-%m-%d %H:%M:%S") + "\n" + "".join(traceback.format_exception(exc)) + "\n")
            return f"  (details: {path})"
        except Exception:
            return ""

    # ------------------------------------------------------------- input
    def send(self) -> None:
        text = self.draft.strip()
        if not text:
            return
        if text.startswith("/") and "\n" not in text:
            self.draft, self.cursor = "", 0
            self.run_command(text)
            return
        if self.busy:
            self.toast("GENESIS is working. Press Esc to stop it.")
            return
        self.history.append(text)
        self.history_index = None
        self.draft, self.cursor = "", 0
        with self.lock:
            self.messages = self.messages + [{"role": "user", "content": text}]
            self.events, self.error, self.live, self.busy = [], "", None, True
        self.cancel.clear()
        self.set_mood("idle")
        self.scroll = 0
        threading.Thread(target=self._chat, args=(text,), daemon=True).start()

    def run_command(self, text: str) -> None:
        name = text.split()[0].lower()
        if name == "/help":
            self.open_help()
        elif name == "/new":
            if self.busy:
                self.toast("Wait for GENESIS to finish first")
                return
            self.session_id = self.store.create_session()["id"]
            self.messages, self.events, self.error, self.scroll = [], [], "", 0
            self.toast("New conversation")
        elif name == "/sessions":
            self.open_sessions()
        elif name == "/files":
            self.view, self.focus = "files", "files"
        elif name == "/copy":
            self.copy_latest_reply(code_only=text.split()[1:2] == ["code"])
        elif name == "/paste":
            self.paste_from_device()
        elif name == "/sidebar":
            self.toggle_sidebar()
        elif name == "/mouse":
            self.mouse = not self.mouse
            getattr(self.c, "set_mouse", lambda _: None)(self.mouse)
            self.toast("Wheel scrolling on" if self.mouse else "Mouse selection on · PgUp/PgDn scroll")
        elif name == "/dashboard":
            self.view, self.focus = "dashboard", "input"
        elif name == "/chat":
            self.view, self.focus = "chat", "input"
        elif name == "/models":
            self.view, self.focus = "chat", "input"
            self.open_settings()
            self.modal["page"], self.modal["selected"] = "models", 0
            self._refresh_settings_modal()
        elif name in {"/settings", "/setting"}:
            self.open_settings()
        elif name in {"/quit", "/exit"}:
            self.quit = True
        else:
            self.toast(f"Unknown command {name}. Type /help.")

    def insert(self, text: str) -> None:
        self.draft = self.draft[: self.cursor] + text + self.draft[self.cursor:]
        self.cursor += len(text)

    def paste(self, text: str) -> None:
        """Insert pasted text as is: its line breaks never send the message."""
        text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", "    ")
        text = "".join(ch for ch in text if ch == "\n" or ch.isprintable())
        room = MAX_DRAFT - len(self.draft)
        if len(text) > room:
            self.toast("Paste shortened: message too long")
        self.view, self.focus = "chat", "input"
        self.insert(text[:max(0, room)])

    def paste_from_device(self) -> None:
        command = _clipboard_command("paste")
        if command is None:
            self.toast("No clipboard tool · use your terminal's Paste")
            return
        try:
            result = subprocess.run(command, capture_output=True, timeout=5, check=True)
        except (OSError, subprocess.SubprocessError):
            self.toast("Clipboard unavailable · use your terminal's Paste")
            return
        self.paste(result.stdout.decode("utf-8", "replace"))

    def toggle_sidebar(self) -> None:
        if self.c.size()[1] < SIDEBAR_MIN_WIDTH:
            self.toast("Screen too narrow for the side panel · use /files")
            return
        self.sidebar = not self.sidebar
        if not self.sidebar:
            self.focus = "input"

    def handle(self, key: str | None) -> None:
        if key is None or key == "resize":
            return
        if key.startswith("paste:"):
            if not self.modal:
                self.paste(key[6:])
            return
        if self.modal:
            self._handle_modal(key)
            return
        if key in {"f10", "ctrl-q"}:
            self.quit = True
        elif key == "ctrl-c":
            if self.busy:
                self.cancel.set()
            else:
                self.quit = True
        elif key == "f1":
            self.open_help()
        elif key == "ctrl-b":
            self.toggle_sidebar()
        elif key == "ctrl-p":
            self.view, self.focus = "chat", "input"
            self.draft, self.cursor, self.slash_index = "/", 1, 0
        elif key == "ctrl-y" and self.view == "chat":
            self.copy_latest_reply()
        elif key in {"f2", "f3", "f4", "f6", "f7"}:
            if key == "f2":
                self.view, self.focus = "dashboard", "input"
            elif key == "f3":
                self.view, self.focus = "chat", "input"
            elif key == "f4":
                self.view, self.focus = "files", "files"
            elif key == "f6":
                self.view, self.focus = "chat", "input"
                self.open_settings()
                self.modal["page"], self.modal["selected"] = "models", 0
                self._refresh_settings_modal()
            elif key == "f7":
                self.view, self.focus = "chat", "input"
                self.open_settings()
        elif key == "esc":
            if self.busy:
                self.cancel.set()
            elif self.focus == "files":
                self.focus = "input"
                if self.view == "files":
                    self.view = "chat"
            else:
                self.draft, self.cursor = "", 0
        elif key == "tab":
            if self.view == "files" and self.focus == "files":
                self.view, self.focus = "chat", "input"
            elif self.draft.startswith("/") and self._slash_matches():
                matches = self._slash_matches()
                self.draft = matches[self.slash_index % len(matches)][0] + " "
                self.cursor = len(self.draft)
            elif self.focus == "files":
                self.focus = "input"
            else:
                self.focus = "files"
                if not (self.sidebar and self.messages and self.c.size()[1] >= SIDEBAR_MIN_WIDTH):
                    self.view = "files"  # no side panel on screen: open the full explorer
        elif key == "pgup":
            self.scroll += max(3, self.c.size()[0] - 10)
        elif key == "pgdn":
            self.scroll = max(0, self.scroll - max(3, self.c.size()[0] - 10))
        elif key == "wheelup":
            self.scroll += 3
        elif key == "wheeldown":
            self.scroll = max(0, self.scroll - 3)
        elif key == "f5":
            self.entries = _safe_entries(self.root, self.relative)
            self.selected = 0
            self.toast("Files refreshed")
        elif self.focus == "files":
            self._handle_files(key)
        else:
            self._handle_input(key)

    def copy_latest_reply(self, code_only: bool = False) -> None:
        """Copy the latest reply with the device clipboard tool, else through terminal OSC 52."""
        content = next(
            (str(message.get("content", "")) for message in reversed(self.messages)
             if str(message.get("role", "")).lower() == "assistant"),
            "",
        )
        if code_only:
            content = last_code_block(content)
        if not content:
            self.toast("No code block to copy" if code_only else "No GENESIS response to copy")
            return
        command = _clipboard_command("copy")
        if command:
            try:
                subprocess.run(command, input=content.encode("utf-8"), timeout=5, check=True,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                self.toast("Copied to clipboard")
                return
            except (OSError, subprocess.SubprocessError):
                pass  # e.g. Termux:API app missing: fall back to the terminal
        # Keep OSC 52 within conservative terminal clipboard limits.
        payload = content.encode("utf-8")[:100_000]
        encoded = base64.b64encode(payload).decode("ascii")
        try:
            os.write(1, ("\x1b]52;c;" + encoded + "\x07").encode("ascii"))
            self.toast("Sent to terminal clipboard")
        except OSError:
            self.toast("Clipboard unavailable · use terminal text selection")

    def _handle_files(self, key: str) -> None:
        if key in {"up", "k"}:
            self.selected = max(0, self.selected - 1)
        elif key in {"down", "j"}:
            self.selected = min(max(0, len(self.entries) - 1), self.selected + 1)
        elif key == "backspace" and self.relative != Path("."):
            self.relative = self.relative.parent
            self.entries, self.selected = _safe_entries(self.root, self.relative), 0
        elif key == "enter" and self.entries:
            item = self.entries[self.selected]
            if item.is_dir():
                self.relative = item.relative_to(self.root)
                self.entries, self.selected = _safe_entries(self.root, self.relative), 0
            else:
                self.open_viewer(item)

    def _handle_input(self, key: str) -> None:
        slash = self.draft.startswith("/") and "\n" not in self.draft
        if key == "alt-enter":
            self.insert("\n")
        elif key == "enter":
            if self.draft[: self.cursor].endswith("\\"):
                self.draft = self.draft[: self.cursor - 1] + "\n" + self.draft[self.cursor:]
            elif slash and self._slash_matches() and self.draft.strip() != self._slash_matches()[self.slash_index % len(self._slash_matches())][0] \
                    and " " not in self.draft.strip():
                self.draft = self._slash_matches()[self.slash_index % len(self._slash_matches())][0]
                self.cursor = len(self.draft)
                self.send()
                return
            else:
                self.send()
                return
            self.cursor += 0
        elif key == "backspace":
            if self.cursor:
                self.draft = self.draft[: self.cursor - 1] + self.draft[self.cursor:]
                self.cursor -= 1
        elif key == "delete":
            self.draft = self.draft[: self.cursor] + self.draft[self.cursor + 1:]
        elif key == "left":
            self.cursor = max(0, self.cursor - 1)
        elif key == "right":
            self.cursor = min(len(self.draft), self.cursor + 1)
        elif key in {"home", "ctrl-a"}:
            self.cursor = 0
        elif key in {"end", "ctrl-e"}:
            self.cursor = len(self.draft)
        elif key == "ctrl-u":
            self.draft, self.cursor = "", 0
        elif key == "ctrl-k":
            self.draft, self.cursor = "/", 1
        elif key == "up":
            if slash:
                self.slash_index -= 1
            elif self.history:
                self.history_index = len(self.history) - 1 if self.history_index is None else max(0, self.history_index - 1)
                self.draft = self.history[self.history_index]
                self.cursor = len(self.draft)
        elif key == "down":
            if slash:
                self.slash_index += 1
            elif self.history_index is not None:
                self.history_index += 1
                if self.history_index >= len(self.history):
                    self.history_index, self.draft = None, ""
                else:
                    self.draft = self.history[self.history_index]
                self.cursor = len(self.draft)
        elif len(key) == 1 and key.isprintable() and len(self.draft) < MAX_DRAFT:
            self.insert(key)
            self.slash_index = 0

    def _handle_modal(self, key: str) -> None:
        modal = self.modal or {}
        kind = modal.get("kind")
        page = max(3, self.c.size()[0] - 12)
        if kind == "settings":
            page_name = modal.get("page", "home")
            if key in {"esc", "q", "ctrl-c"}:
                if page_name == "home":
                    self.modal = None
                else:
                    modal["page"], modal["selected"] = "home", 0
                    self._refresh_settings_modal()
                return
            if key in {"up", "k"}:
                modal["selected"] = max(0, modal.get("selected", 0) - 1)
                self._refresh_settings_modal()
                return
            if key in {"down", "j"}:
                modal["selected"] = min(max(0, len(modal.get("items", [])) - 1), modal.get("selected", 0) + 1)
                self._refresh_settings_modal()
                return
            if key == "enter":
                items = modal.get("items", [])
                selected = modal.get("selected", 0)
                if page_name == "home" and items:
                    modal["page"], modal["selected"] = items[selected][0], 0
                    self._refresh_settings_modal()
                elif page_name == "models" and items:
                    kind_name, value = items[selected]
                    if kind_name == "installed":
                        from genesis_core.config import read_settings, write_settings
                        settings = read_settings()
                        settings.pop("model", None)
                        settings["native"] = {"file": value.name}
                        write_settings(settings)
                        self.toast(f"Primary model set: {value.name} · restart to apply")
                        self.modal = None
                    else:
                        self._start_model_download(value)
                elif page_name == "agent" and items:
                    from genesis_core.config import read_settings, write_settings
                    settings = read_settings()
                    profile = dict(settings.get("profile") or {})
                    profile["autonomy"] = items[selected][0]
                    settings["profile"] = profile
                    write_settings(settings)
                    self.toast(f"Autonomy saved: {items[selected][1]}")
                    self._refresh_settings_modal()
                elif page_name == "research" and items:
                    from genesis_core.config import get_search_settings, set_search_settings
                    key_name = items[selected][0]
                    set_search_settings(key_name, get_search_settings()["searxng_url"])
                    self.toast(f"Research provider saved: {items[selected][1]}")
                    self._refresh_settings_modal()
                return
            if page_name == "models" and key.lower() == "d":
                items = modal.get("items", [])
                selected = modal.get("selected", 0)
                if items and items[selected][0] == "installed":
                    from genesis_core.config import read_settings
                    active = (read_settings().get("native") or {}).get("file")
                    path = items[selected][1]
                    if path.name == active:
                        self.toast("Select another primary model before removing this one")
                    else:
                        self.modal = {"kind": "settings_delete", "path": path,
                                      "title": "REMOVE MODEL?", "lines": [
                                          (path.name, "title"), ("This permanently deletes the local file.", "warn"),
                                          ("Press Y to confirm or Esc to cancel.", "dim")],
                                      "hint": "Y confirm · Esc cancel"}
                return
            if key in {"pgup", "home"}:
                modal["selected"] = 0
                self._refresh_settings_modal()
            return
        if kind == "model_download":
            if key == "esc":
                if modal.get("finished"):
                    self.modal = {"kind": "settings", "page": "models", "selected": 0}
                    self._refresh_settings_modal()
                else:
                    modal["cancel"].set()
                    modal["status"] = "Cancelling…"
                return
            if key == "enter" and modal.get("finished"):
                self.modal = {"kind": "settings", "page": "models", "selected": 0}
                self._refresh_settings_modal()
            return
        if kind == "settings_delete":
            if key.lower() == "y":
                from genesis_core.config import read_settings, write_settings
                path = modal["path"]
                try:
                    path.unlink()
                    settings = read_settings()
                    if (settings.get("native") or {}).get("file") == path.name:
                        settings.pop("native", None)
                        write_settings(settings)
                    self.toast(f"Removed {path.name}")
                except OSError as exc:
                    self.toast(f"Could not remove model: {exc}")
                self.modal = {"kind": "settings", "page": "models", "selected": 0}
                self._refresh_settings_modal()
            elif key in {"esc", "n", "N", "q"}:
                self.modal = {"kind": "settings", "page": "models", "selected": 0}
                self._refresh_settings_modal()
            return
        if kind == "approval":
            if key in {"y", "Y", "enter"}:
                self._approval_result = True
            elif key in {"a", "A"}:
                self.always.add(modal.get("tool", ""))
                self._approval_result = True
            elif key in {"n", "N", "esc", "ctrl-c"}:
                self._approval_result = False
            elif key in {"up", "k"}:
                modal["scroll"] = max(0, modal.get("scroll", 0) - 1)
                return
            elif key in {"down", "j"}:
                modal["scroll"] = modal.get("scroll", 0) + 1
                return
            elif key == "pgup":
                modal["scroll"] = max(0, modal.get("scroll", 0) - page)
                return
            elif key == "pgdn":
                modal["scroll"] = modal.get("scroll", 0) + page
                return
            else:
                return
            self.modal = None
            self._approval_event.set()
            return
        if key in {"esc", "q", "ctrl-c"}:
            self.modal = None
        elif kind == "sessions":
            items = modal["items"]
            if key in {"up", "k"}:
                modal["selected"] = max(0, modal["selected"] - 1)
            elif key in {"down", "j"}:
                modal["selected"] = min(len(items) - 1, modal["selected"] + 1)
            elif key == "enter" and not self.busy:
                self.session_id = items[modal["selected"]]["id"]
                self.messages = self.store.list_messages(self.session_id)
                self.events, self.error, self.scroll, self.modal = [], "", 0, None
            modal["lines"] = [(("› " if i == modal["selected"] else "  ") + s["title"], "sel" if i == modal["selected"] else "plain")
                              for i, s in enumerate(items)]
        elif key in {"up", "k"}:
            modal["scroll"] = max(0, modal.get("scroll", 0) - 1)
        elif key in {"down", "j"}:
            modal["scroll"] = modal.get("scroll", 0) + 1
        elif key == "pgup":
            modal["scroll"] = max(0, modal.get("scroll", 0) - page)
        elif key == "pgdn":
            modal["scroll"] = modal.get("scroll", 0) + page
        elif key == "home":
            modal["scroll"] = 0

    # ------------------------------------------------------------- main loop
    def run(self) -> None:
        if not self.model_ok:
            threading.Thread(target=self._warm_up, daemon=True).start()
        set_paste = getattr(self.c, "set_paste", lambda _: None)
        set_paste(True)
        try:
            while not self.quit:
                self.draw()
                self.handle(self.c.key(80))
        finally:
            set_paste(False)
            self.cancel.set()
            self._approval_event.set()


def run_workbench(
    agent: Any,
    store: Any,
    session_id: str,
    workspace: str | Path,
    model_label: str,
    on_model_ready: Callable[[], None] | None = None,
) -> bool:
    """Open the full-screen workbench. Returns False when no real terminal is available."""
    from genesis_core import app
    from genesis_core.config import read_settings

    if not app.interactive():
        return False
    autonomy = (read_settings().get("profile") or {}).get("autonomy", "careful")
    try:
        app._with_curses(lambda canvas: Workbench(
            canvas, agent, store, session_id, workspace, model_label, on_model_ready, autonomy).run())
        return True
    except KeyboardInterrupt:
        return True
    except (OSError, AttributeError) as exc:
        print(f"Workbench unavailable: {exc}")
        return False
