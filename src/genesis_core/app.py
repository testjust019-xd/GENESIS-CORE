"""The GENESIS full-screen terminal app: launcher, first-run setup and install screens.

Runs on curses' alternate screen, so it opens like nano or Claude Code and gives the
terminal back untouched when it exits. All drawing goes through :class:`Canvas`, which has
a curses implementation and an in-memory one used by the tests.
"""

from __future__ import annotations

import getpass
import locale
import os
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

try:  # curses is missing on some Windows Pythons
    import curses
except ImportError:  # pragma: no cover
    curses = None  # type: ignore[assignment]

from genesis_core import model_hub, setup_core

BACK = object()


class Aborted(Exception):
    """The user left the app (Ctrl+C)."""


# ------------------------------------------------------------------ canvas
class Canvas:
    """Minimal drawing surface. Styles: plain, title, accent, dim, ok, warn, err, sel."""

    def size(self) -> tuple[int, int]:
        raise NotImplementedError

    def clear(self) -> None:
        raise NotImplementedError

    def put(self, y: int, x: int, text: str, style: str = "plain") -> None:
        raise NotImplementedError

    def refresh(self) -> None:
        pass

    def key(self, timeout_ms: int = 100) -> str | None:
        raise NotImplementedError


class CursesCanvas(Canvas):
    def __init__(self, screen: Any) -> None:
        self.screen = screen
        curses.curs_set(0)
        screen.keypad(True)
        self._pending: list[Any] = []
        try:
            # Enable mouse reporting so the scroll wheel works in browser terminals
            # (Codespace, VS Code) where PgUp/PgDn are intercepted by the browser.
            curses.mousemask(curses.ALL_MOUSE_EVENTS | curses.REPORT_MOUSE_POSITION)
        except curses.error:
            pass
        self.styles = {"plain": 0, "title": curses.A_BOLD, "dim": curses.A_DIM, "sel": curses.A_REVERSE, "code": 0}
        try:
            curses.start_color()
            curses.use_default_colors()
            pairs = {"accent": curses.COLOR_CYAN, "ok": curses.COLOR_GREEN,
                     "warn": curses.COLOR_YELLOW, "err": curses.COLOR_RED}
            for index, (name, colour) in enumerate(pairs.items(), start=1):
                curses.init_pair(index, colour, -1)
                self.styles[name] = curses.color_pair(index)
            self.styles["accent"] |= curses.A_BOLD
            self.styles["code"] = self.styles["ok"]
        except curses.error:
            for name in ("accent", "ok", "warn", "err"):
                self.styles[name] = curses.A_BOLD
        self._init_panel_styles()

    def _init_panel_styles(self) -> None:
        """Shaded input box on 256-colour terminals; plain styles everywhere else."""
        fallback = {"panel": "plain", "panel_dim": "dim", "panel_accent": "accent"}
        for name, base in fallback.items():
            self.styles[name] = self.styles.get(base, 0)
        try:
            if curses.COLORS < 256:
                return
            for index, (name, colour) in enumerate((("panel", 253), ("panel_dim", 245), ("panel_accent", 80)), 10):
                curses.init_pair(index, colour, 235)
                self.styles[name] = curses.color_pair(index)
        except (curses.error, AttributeError):
            pass

    def set_paste(self, enabled: bool) -> None:
        """Bracketed paste: the terminal marks pasted text so newlines in it do not send."""
        try:
            os.write(1, b"\x1b[?2004h" if enabled else b"\x1b[?2004l")
        except OSError:
            pass

    def set_mouse(self, enabled: bool) -> None:
        """Mouse reporting gives wheel scrolling; turning it off restores drag-to-select."""
        try:
            curses.mousemask(curses.ALL_MOUSE_EVENTS | curses.REPORT_MOUSE_POSITION if enabled else 0)
        except curses.error:
            pass

    def size(self) -> tuple[int, int]:
        return self.screen.getmaxyx()

    def clear(self) -> None:
        self.screen.erase()

    def put(self, y: int, x: int, text: str, style: str = "plain") -> None:
        height, width = self.size()
        if y < 0 or y >= height or x >= width:
            return
        text = text[: max(0, width - x - (1 if y == height - 1 else 0))]
        try:
            self.screen.addstr(y, max(0, x), text, self.styles.get(style, 0))
        except curses.error:
            pass

    def refresh(self) -> None:
        self.screen.refresh()

    def _read(self, timeout_ms: int) -> Any:
        if self._pending:
            return self._pending.pop(0)
        self.screen.timeout(timeout_ms)
        try:
            return self.screen.get_wch()
        except curses.error:
            return None

    def _escape(self) -> str:
        """Tell a lone Esc apart from Alt+Enter and a bracketed paste."""
        seen: list[Any] = []
        for expected in "[200~":
            code = self._read(30)
            if code is not None:
                seen.append(code)
            if not seen[1:] and code in ("\n", "\r"):
                return "alt-enter"
            if code != expected:
                self._pending = seen + self._pending
                return "esc"
        text: list[str] = []
        end = "\x1b[201~"
        tail = ""
        while True:
            code = self._read(500)
            if code is None:  # the terminal never closed the paste: keep what arrived
                break
            if code == curses.KEY_ENTER:
                code = "\n"
            if not isinstance(code, str):
                continue
            text.append(code)
            tail = (tail + code)[-len(end):]
            if tail == end:
                del text[-len(end):]
                break
        return "paste:" + "".join(text)

    def key(self, timeout_ms: int = 100) -> str | None:
        try:
            code = self._read(timeout_ms)
            if code == "\x1b":
                return self._escape()
        except KeyboardInterrupt:
            return "ctrl-c"
        if code is None:
            return None
        if code == curses.KEY_MOUSE:
            try:
                _, _, _, _, bstate = curses.getmouse()
            except curses.error:
                return None
            if bstate & curses.BUTTON4_PRESSED:
                return "wheelup"
            button5 = getattr(curses, "BUTTON5_PRESSED", 0)
            if button5 and bstate & button5:
                return "wheeldown"
            return None
        if isinstance(code, str):
            fixed = {"\n": "enter", "\r": "enter", "\x1b": "esc", "\x7f": "backspace", "\x08": "backspace",
                     "\t": "tab", "\x03": "ctrl-c"}
            if code in fixed:
                return fixed[code]
            if len(code) == 1 and ord(code) < 32:
                return "ctrl-" + chr(ord(code) + 96)
            return code
        names = {curses.KEY_UP: "up", curses.KEY_DOWN: "down", curses.KEY_LEFT: "left",
                 curses.KEY_RIGHT: "right", curses.KEY_ENTER: "enter", curses.KEY_BACKSPACE: "backspace",
                 curses.KEY_RESIZE: "resize", curses.KEY_HOME: "home", curses.KEY_END: "end",
                 curses.KEY_PPAGE: "pgup", curses.KEY_NPAGE: "pgdn", curses.KEY_DC: "delete",
                 curses.KEY_F1: "f1", curses.KEY_F2: "f2", curses.KEY_F3: "f3", curses.KEY_F4: "f4",
                 curses.KEY_F5: "f5", curses.KEY_F6: "f6", curses.KEY_F7: "f7", curses.KEY_F10: "f10"}
        return names.get(code)


class FakeCanvas(Canvas):
    """In-memory canvas driven by a scripted key list (used by tests and screenshots)."""

    def __init__(self, keys: list[str] | None = None, width: int = 80, height: int = 28) -> None:
        self.keys = list(keys or [])
        self.width, self.height = width, height
        self.frames: list[list[str]] = []
        self._grid: list[list[str]] = []
        self.clear()

    def size(self) -> tuple[int, int]:
        return self.height, self.width

    def clear(self) -> None:
        self._grid = [[" "] * self.width for _ in range(self.height)]

    def put(self, y: int, x: int, text: str, style: str = "plain") -> None:
        if 0 <= y < self.height:
            for offset, char in enumerate(text):
                if 0 <= x + offset < self.width:
                    self._grid[y][x + offset] = char

    def refresh(self) -> None:
        self.frames.append(["".join(row).rstrip() for row in self._grid])

    def key(self, timeout_ms: int = 100) -> str | None:
        if not self.keys:
            raise EOFError("scripted keys exhausted")
        value = self.keys.pop(0)
        if value == "":
            time.sleep(0.005)  # idle tick: lets background jobs make progress
            return None
        return value

    def text(self) -> str:
        return "\n".join(self.frames[-1]) if self.frames else ""

    def seen(self, needle: str) -> bool:
        return any(needle in line for frame in self.frames for line in frame)


# ------------------------------------------------------------------ drawing helpers
UTF8 = (locale.getpreferredencoding(False) or "").lower().replace("-", "") == "utf8"
G = {
    "dot": "●" if UTF8 else "*", "ring": "○" if UTF8 else "o", "check": "✔" if UTF8 else "+",
    "cross": "✖" if UTF8 else "x", "skip": "·" if UTF8 else "-", "arrow": "›" if UTF8 else ">",
    "lock": "◌" if UTF8 else "~", "bar_full": "█" if UTF8 else "#", "bar_empty": "░" if UTF8 else ".",
    "star": "★" if UTF8 else "*", "spin": "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏" if UTF8 else "|/-\\",
}

ORB = {
    "idle": ("  ╭───╮  ", " ╱ ◉ ◉ ╲ ", "│   ▾   │", " ╲_____╱ "),
    "blink": ("  ╭───╮  ", " ╱ ─ ─ ╲ ", "│   ▾   │", " ╲_____╱ "),
    "happy": ("  ╭───╮  ", " ╱ ^ ^ ╲ ", "│   ◡   │", " ╲_____╱ "),
    "work": ("  ╭───╮  ", " ╱ ◉ ◉ ╲ ", "│   ○   │", " ╲_____╱ "),
}
ORB_ASCII = {
    "idle": ("  .---.  ", " / o o \\ ", "|   v   |", " \\_____/ "),
    "blink": ("  .---.  ", " / - - \\ ", "|   v   |", " \\_____/ "),
    "happy": ("  .---.  ", " / ^ ^ \\ ", "|   u   |", " \\_____/ "),
    "work": ("  .---.  ", " / o o \\ ", "|   o   |", " \\_____/ "),
}


def draw_orb(c: Canvas, top: int, center: int, tick: int, mood: str = "idle") -> None:
    frames = ORB if UTF8 else ORB_ASCII
    pose = mood
    if mood == "idle" and tick % 30 in {20, 21}:
        pose = "blink"
    style = "accent" if (tick // 6) % 2 == 0 or mood != "idle" else "title"
    for offset, line in enumerate(frames[pose]):
        c.put(top + offset, center - len(line) // 2, line, style)


def wrap(text: str, width: int) -> list[str]:
    lines: list[str] = []
    for paragraph in text.split("\n"):
        current = ""
        for word in paragraph.split():
            while len(word) > width:  # a long path or URL must not run off the screen
                if current:
                    lines.append(current)
                    current = ""
                lines.append(word[:width])
                word = word[width:]
            if current and len(current) + 1 + len(word) > width:
                lines.append(current)
                current = word
            else:
                current = f"{current} {word}".strip()
        lines.append(current)
    return lines


@dataclass
class Layout:
    width: int
    left: int
    top: int
    center: int


def layout(c: Canvas, orb: bool = True) -> Layout:
    height, width = c.size()
    card = max(1, min(width - 4, 66))
    return Layout(width=card, left=max(0, (width - card) // 2), top=2, center=width // 2)


def frame(c: Canvas, step: tuple[int, int] | None, hint: str, title: str = "GENESIS") -> Layout:
    """Header, optional step dots, footer hint. Returns the card layout."""
    c.clear()
    height, width = c.size()
    c.put(0, 2, title, "accent")
    if step:
        index, total = step
        dots = " ".join(G["dot"] if i <= index else G["ring"] for i in range(total))
        c.put(0, max(2, width - len(dots) - 2), dots, "accent")
    c.put(height - 1, 2, hint[: max(0, width - 4)], "dim")
    return layout(c)


def too_small(c: Canvas) -> bool:
    height, width = c.size()
    if height >= 12 and width >= 32:
        return False
    c.clear()
    c.put(0, 0, "Please enlarge the terminal", "warn")
    c.put(1, 0, "(at least 32x12).", "dim")
    c.refresh()
    return True


def header_orb(c: Canvas, lay: Layout, tick: int, mood: str = "idle") -> int:
    """Draw the face when the screen is tall enough; return the first free row."""
    if c.size()[0] < 22:  # e.g. a phone with its keyboard open: the text matters more
        return lay.top
    draw_orb(c, lay.top, lay.center, tick, mood)
    return lay.top + 5


# ------------------------------------------------------------------ widgets
@dataclass
class Option:
    label: str
    detail: str = ""
    badge: str = ""
    disabled: bool = False
    value: Any = None


def choose(c: Canvas, question: str, options: list[Option], *, step: tuple[int, int] | None = None,
           intro: str = "", default: int = 0, hint: str = "↑↓ choose   Enter confirm   Esc back",
           mood: str = "idle", footer_toggle: tuple[str, bool] | None = None) -> Any:
    """Single-choice list. Returns the option index, BACK, or ('toggle', state)."""
    selected = default if 0 <= default < len(options) and not options[default].disabled else next(
        (i for i, o in enumerate(options) if not o.disabled), 0)
    tick = 0
    all_disabled = all(o.disabled for o in options)
    toggle = footer_toggle[1] if footer_toggle else False
    while True:
        if too_small(c):
            key = c.key(200)
            if key == "ctrl-c":
                raise Aborted()
            continue
        shown_hint = hint + ("   R remember" if footer_toggle else "")
        lay = frame(c, step, shown_hint)
        y = header_orb(c, lay, tick, mood)
        for line in wrap(question, lay.width):
            c.put(y, lay.left, line, "title")
            y += 1
        if intro:
            for line in wrap(intro, lay.width):
                c.put(y, lay.left, line, "dim")
                y += 1
        y += 1
        height, _ = c.size()
        room = max(1, height - y - 2)
        narrow = any(len(o.detail) > lay.width - 4 for o in options)
        per = 2 if any(o.detail for o in options) and not narrow else 1
        # On a narrow screen only the highlighted detail is shown, in full, under the list.
        below = wrap(options[selected].detail, lay.width) if narrow and options[selected].detail else []
        room = max(1, room - (len(below) + 1 if below else 0))
        visible = max(1, room // per)
        start = max(0, min(selected - visible + 1, len(options) - visible)) if selected >= visible else 0
        for index in range(start, min(len(options), start + visible)):
            option = options[index]
            marker = G["arrow"] if index == selected and not all_disabled else " "
            style = "dim" if option.disabled else ("sel" if index == selected else "plain")
            label = f" {marker} {option.label}"
            badge = f" {option.badge} " if option.badge else ""
            space = lay.width - len(badge)
            if len(label) > space:
                label = label[: space - 1] + ("…" if UTF8 else ".")
            c.put(y, lay.left, label.ljust(space), style)
            if badge:
                c.put(y, lay.left + lay.width - len(badge), badge, "dim" if option.disabled else "accent")
            if option.detail and per == 2:
                c.put(y + 1, lay.left + 4, option.detail[: lay.width - 4], "dim")
            y += per
        for line in below:
            y += 1
            if y < height - 1:
                c.put(y, lay.left, line, "dim")
        y += 1 if below else 0
        if footer_toggle:
            c.put(y + 1, lay.left, f"[{'x' if toggle else ' '}] {footer_toggle[0]}", "dim")
        c.refresh()
        tick += 1
        key = c.key(120)
        if key is None or key == "resize":
            continue
        if key == "ctrl-c":
            raise Aborted()
        if key in {"up", "k"}:
            selected = _move(options, selected, -1)
        elif key in {"down", "j", "tab"}:
            selected = _move(options, selected, 1)
        elif key in {"r", "R"} and footer_toggle:
            toggle = not toggle
        elif key == "enter" and all(o.disabled for o in options):
            return 0  # informational list: Enter simply continues
        elif key == "enter" and not options[selected].disabled:
            return ("toggle", selected, toggle) if footer_toggle else selected
        elif key == "esc":
            return BACK
        elif key.isdigit() and 1 <= int(key) <= len(options) and not options[int(key) - 1].disabled:
            selected = int(key) - 1


def _move(options: list[Option], index: int, step: int) -> int:
    for _ in range(len(options)):
        index = (index + step) % len(options)
        if not options[index].disabled:
            return index
    return index


def ask_text(c: Canvas, question: str, *, step: tuple[int, int] | None = None, default: str = "",
             intro: str = "", limit: int = 40) -> Any:
    value = default
    tick = 0
    while True:
        lay = frame(c, step, "Type your answer   Enter confirm   Esc back")
        y = header_orb(c, lay, tick)
        for line in wrap(question, lay.width):
            c.put(y, lay.left, line, "title")
            y += 1
        if intro:
            for line in wrap(intro, lay.width):
                c.put(y, lay.left, line, "dim")
                y += 1
        y += 1
        cursor = "_" if (tick // 4) % 2 == 0 else " "
        c.put(y, lay.left, f" {G['arrow']} {value}{cursor}", "accent")
        c.refresh()
        tick += 1
        key = c.key(120)
        if key is None or key == "resize":
            continue
        if key == "ctrl-c":
            raise Aborted()
        if key == "enter":
            return value.strip()
        if key == "esc":
            return BACK
        if key == "backspace":
            value = value[:-1]
        elif len(key) == 1 and key.isprintable() and len(value) < limit:
            value += key


def show_page(c: Canvas, headline: str, lines: list[str], *, step: tuple[int, int] | None = None,
              hint: str = "Enter continue   Esc back", mood: str = "idle", style: str = "plain") -> Any:
    tick = 0
    while True:
        lay = frame(c, step, hint)
        y = header_orb(c, lay, tick, mood)
        for line in wrap(headline, lay.width):
            c.put(y, lay.left, line, "title")
            y += 1
        y += 1
        for raw in lines:
            for line in wrap(raw, lay.width):
                c.put(y, lay.left, line, style)
                y += 1
        c.refresh()
        tick += 1
        key = c.key(120)
        if key in {None, "resize"}:
            continue
        if key == "ctrl-c":
            raise Aborted()
        if key == "enter":
            return True
        if key == "esc":
            return BACK


# ------------------------------------------------------------------ setup wizard
@dataclass
class WizardResult:
    name: str = ""
    heard_from: str | None = None
    autonomy: str = "careful"
    model: model_hub.CatalogModel | None = None
    with_search: bool = True


def default_name() -> str:
    try:
        return getpass.getuser().replace("_", " ").replace(".", " ").title()
    except Exception:
        return ""


def model_options(memory_total_bytes: int | None) -> tuple[list[Option], int]:
    recommended = model_hub.recommend(memory_total_bytes)
    options, default = [], 0
    for index, model in enumerate(model_hub.CATALOG):
        fit = setup_core.model_fit(model, memory_total_bytes)
        badge = f"{model.size_gb:.1f} GB"
        if model.key == recommended.key:
            badge = f"{G['star']} {badge}"
            default = index
        warning = "  may be too heavy for this machine" if fit == "heavy" else ""
        options.append(Option(model.title, f"{model.note}{warning}", badge, value=model))
    options.append(Option("Skip for now", "I will add a model later with /model install", value=None))
    return options, default


def run_wizard(c: Canvas, memory_total_bytes: int | None = None) -> WizardResult | None:
    """Ask the first-run questions. Returns None when the user quits."""
    result = WizardResult()
    total = 6
    index = 0
    try:
        while True:
            if index == 0:
                outcome = show_page(c, "Welcome to GENESIS", [
                    "An agent that runs on your own machine and gets better only when it can prove it.",
                    "",
                    "A few quick questions, then GENESIS installs what it needs.",
                ], step=(0, total), hint="Enter start   Ctrl+C quit", mood="happy")
                if outcome is True:
                    index = 1
            elif index == 1:
                outcome = ask_text(c, "What should GENESIS call you?", step=(1, total),
                                   default=result.name or default_name(), intro="Just a first name is fine.")
                if outcome is BACK:
                    index = 0
                elif outcome:
                    result.name = outcome
                    index = 2
            elif index == 2:
                options = [Option(label, value=key) for key, label in setup_core.HEARD_FROM]
                options.append(Option("Prefer not to say", value=None))
                outcome = choose(c, f"Nice to meet you, {result.name}. How did you hear about GENESIS?",
                                 options, step=(2, total))
                if outcome is BACK:
                    index = 1
                else:
                    result.heard_from = options[outcome].value
                    index = 3
            elif index == 3:
                options = [Option(label, detail, value=key) for key, label, detail in setup_core.AUTONOMY]
                outcome = choose(c, "How much freedom should GENESIS have?", options, step=(3, total),
                                 intro="You can change this later in settings.",
                                 default=[o.value for o in options].index(result.autonomy))
                if outcome is BACK:
                    index = 2
                else:
                    result.autonomy = options[outcome].value
                    index = 4
            elif index == 4:
                options = [Option(label, detail, "soon", disabled=True) for _, label, detail in setup_core.PLUGINS]
                outcome = choose(c, "Plugins", options, step=(4, total), hint="Enter continue   Esc back",
                                 intro="Plugins are not available yet. We are finishing the core first.")
                if outcome is BACK:
                    index = 3
                else:
                    index = 5
            elif index == 5:
                options, default = model_options(memory_total_bytes)
                outcome = choose(c, "Pick a model to download", options, step=(5, total), default=default,
                                 intro="It runs on this machine. One click: GENESIS also installs its tools.")
                if outcome is BACK:
                    index = 4
                else:
                    result.model = options[outcome].value
                    return result
    except Aborted:
        return None


# ------------------------------------------------------------------ install screen
def format_size(done: int, total: int) -> str:
    if not total:
        return model_hub.format_size(done) if done else ""
    return f"{model_hub.format_size(done)} / {model_hub.format_size(total)}"


def run_install(c: Canvas, job: setup_core.InstallJob, tips: tuple[str, ...] = setup_core.TIPS,
                clock: Callable[[], float] = time.monotonic) -> str:
    """Show progress while ``job`` runs. Returns 'done', 'cancelled' or 'failed'."""
    job.start()
    started = clock()
    tick = 0
    while True:
        steps = job.snapshot()
        lay = frame(c, None, "Esc cancel (a partial download can be resumed)", "GENESIS · Setting up")
        y = header_orb(c, lay, tick, "work")
        c.put(y, lay.left, "Getting everything ready", "title")
        y += 2
        spin = G["spin"][tick % len(G["spin"])]
        for step in steps:
            mark, style = {"waiting": (G["ring"], "dim"), "running": (spin, "accent"), "done": (G["check"], "ok"),
                           "skipped": (G["skip"], "dim"), "failed": (G["cross"], "err")}[step.status]
            c.put(y, lay.left, f" {mark} {step.label}", style)
            detail = step.detail if step.status != "running" else format_size(step.done, step.total)
            if detail:
                c.put(y, lay.left + max(0, lay.width - len(detail)), detail[-(lay.width // 2):], "dim")
            y += 1
            if step.status == "running" and step.total:
                ratio = min(1.0, step.done / step.total)
                bar = max(10, lay.width - 8)
                full = int(bar * ratio)
                c.put(y, lay.left + 3, G["bar_full"] * full + G["bar_empty"] * (bar - full), "accent")
                c.put(y, lay.left + 4 + bar, f"{int(ratio * 100):>3}%", "plain")
                y += 1
        y += 1
        height, _ = c.size()
        if y < height - 4:
            tip = tips[int((clock() - started) // 7) % len(tips)]
            c.put(y, lay.left, "Did you know?", "dim")
            for line in wrap(tip, lay.width):
                y += 1
                if y < height - 2:
                    c.put(y, lay.left, line, "plain")
        c.refresh()
        if job.finished:
            return "failed" if job.failed else ("cancelled" if job.cancelled else "done")
        tick += 1
        key = c.key(150)
        if key == "ctrl-c" or key == "esc":
            job.cancel()
            job.wait(5)
            return "cancelled"


def install_summary(c: Canvas, job: setup_core.InstallJob, outcome: str) -> str:
    """Final screen after installing. Returns 'continue', 'retry' or 'quit'."""
    steps = job.snapshot()
    lines = []
    for step in steps:
        mark = {"done": G["check"], "skipped": G["skip"], "failed": G["cross"]}.get(step.status, G["ring"])
        lines.append(f"{mark} {step.label}" + (f": {step.detail}" if step.detail else ""))
    if outcome == "done":
        answer = show_page(c, "GENESIS is ready", lines, hint="Enter open GENESIS", mood="happy")
        return "continue" if answer is True else "quit"
    options = [Option("Retry", "Run the failed steps again", value="retry"),
               Option("Continue anyway", "Open GENESIS now; you can install later", value="continue"),
               Option("Quit", value="quit")]
    problems = [line for line in lines if line.startswith(G["cross"])] or lines
    picked = choose(c, "Some steps did not finish", options, intro="\n".join(problems), mood="idle")
    return "quit" if picked is BACK else options[picked].value


def run_setup_flow(c: Canvas, memory_total_bytes: int | None = None,
                   make_job: Callable[[WizardResult], setup_core.InstallJob] | None = None) -> bool:
    """Wizard, install, save. Returns True when GENESIS is ready to open."""
    result = run_wizard(c, memory_total_bytes)
    if result is None:
        return False
    make_job = make_job or (lambda r: setup_core.InstallJob(model=r.model, with_search=r.with_search))
    try:
        while True:
            job = make_job(result)
            outcome = run_install(c, job)
            action = install_summary(c, job, outcome) if outcome != "cancelled" else "continue"
            if action == "retry":
                continue
            if action == "quit":
                return False
            setup_core.save_profile(result.name, result.heard_from, result.autonomy)
            return True
    except Aborted:
        return False


# ------------------------------------------------------------------ launcher
def choose_interface(c: Canvas) -> tuple[str, bool] | None:
    options = [
        Option("Terminal", "GENESIS opens its own full-screen workspace here.", value="terminal"),
        Option("Web", "GENESIS Studio opens in your browser. Everything stays local.", value="web"),
    ]
    try:
        outcome = choose(c, "How do you want to use GENESIS?", options,
                         hint="↑↓ choose   Enter open   Ctrl+C quit", footer_toggle=("Remember my choice", False))
    except Aborted:
        return None
    if outcome is BACK:
        return None
    _, index, remember = outcome
    return options[index].value, remember


def memory_total() -> int | None:
    try:
        from genesis_core.hardware import inspect_hardware
        return inspect_hardware().get("memory_total_bytes")
    except Exception:
        return None


def interactive() -> bool:
    return bool(curses and sys.stdin.isatty() and sys.stdout.isatty() and os.environ.get("TERM") != "dumb")


def _with_curses(function: Callable[[Canvas], Any]) -> Any:
    os.environ.setdefault("ESCDELAY", "25")
    locale.setlocale(locale.LC_ALL, "")
    def run(screen: Any) -> Any:
        try:
            return function(CursesCanvas(screen))
        finally:
            screen.timeout(-1)  # curses reuses the same screen object for the next wrapper

    return curses.wrapper(run)


def run_launcher(mode: str | None = None, ask: bool = False) -> int:
    """Entry point of a bare ``genesis``: pick an interface, run first-time setup, open it."""
    from genesis_core.config import read_settings, write_settings

    if not interactive():
        print("GENESIS needs an interactive terminal. Try: genesis tui   or   genesis studio")
        return 2
    settings = read_settings()
    chosen = mode or (None if ask else settings.get("interface"))
    if chosen not in {"terminal", "web"}:
        picked = _with_curses(choose_interface)
        if picked is None:
            return 0
        chosen, remember = picked
        if remember:
            settings["interface"] = chosen
            write_settings(settings)

    if chosen == "web":
        return launch_web()

    if setup_core.setup_needed(settings):
        ready = _with_curses(lambda c: run_setup_flow(c, memory_total()))
        if not ready:
            print("Setup was not finished. Run genesis again to continue.")
            return 1
    from genesis_core.tui import run_tui
    return run_tui(workbench_only=True)


def launch_web(host: str = "127.0.0.1", port: int = 8765) -> int:
    """Start Studio and open it in the default browser."""
    import threading
    import webbrowser

    from genesis_core import provisioning

    if not provisioning.extra_available("web"):
        print("Installing the web interface…")
        provisioning.ensure_extra("web", report=print)
    try:
        import uvicorn
    except ImportError:
        print('Web dependencies missing. Install with: pip install -e ".[web]"', file=sys.stderr)
        return 2
    from genesis_core.web import app

    url = f"http://{host}:{port}"
    print(f"GENESIS Studio: {url}   (Ctrl+C to stop)")
    threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host=host, port=port, log_level="warning")
    return 0
