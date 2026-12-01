"""Shared first-run logic for the terminal app and the web Studio.

Holds the questions, the autonomy levels, the tips shown while installing, and the
background :class:`InstallJob` that downloads the model and installs GENESIS's tools.
Nothing here draws anything, so both interfaces use exactly the same behaviour.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from genesis_core import model_hub, provisioning
from genesis_core.config import read_settings, write_settings

HEARD_FROM = (
    ("github", "GitHub"),
    ("search", "A web search"),
    ("tiktok", "TikTok"),
    ("youtube", "YouTube"),
    ("friends", "Friends or colleagues"),
    ("x", "X (Twitter)"),
    ("reddit", "Reddit"),
    ("other", "Somewhere else"),
)

AUTONOMY = (
    ("careful", "Careful",
     "GENESIS asks before every change and every network request. Safest, and the default."),
    ("balanced", "Balanced",
     "GENESIS edits files inside its own workspace by itself and still asks before using the network."),
    ("trusted", "Trusted",
     "GENESIS edits workspace files and searches the web by itself. Everything stays reviewable."),
    ("explorer", "Explorer",
     "Like Trusted, and while idle GENESIS also researches current trends and how people write "
     "(slang, abbreviations). Findings wait in an inbox until you approve them."),
)

# Capabilities GENESIS may use without asking, per autonomy level.
AUTO_CAPABILITIES = {
    "careful": [],
    "balanced": ["workspace_write"],
    "trusted": ["workspace_write", "research_network"],
    "explorer": ["workspace_write", "research_network"],
}

PLUGINS = (
    ("browser", "Browser control", "Let GENESIS read and operate web pages for you."),
    ("calendar", "Calendar and email", "Plan your day and draft messages from your own accounts."),
    ("github", "GitHub", "Open issues and pull requests from a conversation."),
    ("voice", "Voice", "Talk to GENESIS and hear it answer."),
)

TIPS = (
    "Type / in the chat to see every command.",
    "GENESIS runs on your machine: your conversations never leave it.",
    "A small model is fast but forgetful. Add documents to the Library so it can look things up.",
    "Skills are measured before they are trusted: GENESIS keeps the evidence.",
    "Missions break a big goal into tasks that you can follow and resume.",
    "Open the Evolution view to see whether GENESIS is actually getting better.",
    "When GENESIS wants to change a file, you see the exact diff before approving.",
    "Research sources stay untrusted until you approve them.",
    "You can switch models any time with /model.",
    "Press Ctrl+K in Studio to jump anywhere.",
    "Use /export to save a conversation as a Markdown file.",
    "If an answer looks invented, ask for the source. GENESIS flags unverified facts.",
)


def permission_profile(settings: dict[str, Any] | None = None) -> dict[str, Any]:
    """Permission profile for ``PermissionManager`` from the saved autonomy level."""
    settings = read_settings() if settings is None else settings
    level = (settings.get("profile") or {}).get("autonomy", "careful")
    return {"auto_allow_capabilities": list(AUTO_CAPABILITIES.get(level, []))}


def setup_needed(settings: dict[str, Any] | None = None) -> bool:
    settings = read_settings() if settings is None else settings
    return not settings.get("onboarding_completed")


def clean_name(value: str) -> str:
    return " ".join(value.split())[:40]


def save_profile(name: str, heard_from: str | None, autonomy: str) -> None:
    if autonomy not in AUTO_CAPABILITIES:
        raise ValueError(f"Unknown autonomy level: {autonomy}")
    valid_sources = {key for key, _ in HEARD_FROM}
    settings = read_settings()
    settings["profile"] = {
        "name": clean_name(name),
        "heard_from": heard_from if heard_from in valid_sources else None,
        "autonomy": autonomy,
    }
    settings["onboarding_completed"] = True
    write_settings(settings)


def remember_native_model(filename: str) -> None:
    settings = read_settings()
    settings.pop("model", None)  # the native choice replaces any explicit runtime choice
    settings["native"] = {"file": filename}
    write_settings(settings)


def model_fit(model: model_hub.CatalogModel, memory_total_bytes: int | None) -> str:
    """'fits', 'heavy' or 'unknown' for a catalogue model on this machine."""
    if not memory_total_bytes:
        return "unknown"
    return "fits" if model.min_ram_gb * model_hub.GB <= memory_total_bytes else "heavy"


class InstallCancelled(Exception):
    """Raised inside a progress callback to stop a running download."""


@dataclass
class InstallStep:
    key: str
    label: str
    status: str = "waiting"  # waiting | running | done | skipped | failed
    detail: str = ""
    done: int = 0
    total: int = 0
    started: float = 0.0


@dataclass
class InstallJob:
    """Downloads the chosen model and prepares GENESIS's tools in the background."""

    model: model_hub.CatalogModel | None = None
    with_search: bool = True
    steps: list[InstallStep] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _cancel: threading.Event = field(default_factory=threading.Event, repr=False)
    _threads: list[threading.Thread] = field(default_factory=list, repr=False)

    def __post_init__(self) -> None:
        if self.model is not None:
            self.steps.append(InstallStep("engine", "Language engine"))
            self.steps.append(InstallStep("model", f"Model: {self.model.title}"))
        self.steps.append(InstallStep("extras", "Interface and document tools"))
        if self.with_search:
            self.steps.append(InstallStep("search", "Private web search"))

    # ---- control
    def start(self) -> None:
        lanes: list[list[str]] = [[], []]
        for step in self.steps:
            lanes[0 if step.key in {"engine", "model"} else 1].append(step.key)
        for keys in lanes:
            if keys:
                thread = threading.Thread(target=self._run_lane, args=(keys,), daemon=True)
                self._threads.append(thread)
                thread.start()

    def cancel(self) -> None:
        self._cancel.set()

    def wait(self, timeout: float | None = None) -> bool:
        deadline = None if timeout is None else time.monotonic() + timeout
        for thread in self._threads:
            thread.join(None if deadline is None else max(0.0, deadline - time.monotonic()))
        return not any(thread.is_alive() for thread in self._threads)

    # ---- state
    def snapshot(self) -> list[InstallStep]:
        with self._lock:
            return [InstallStep(**vars(step)) for step in self.steps]

    @property
    def finished(self) -> bool:
        return bool(self._threads) and not any(thread.is_alive() for thread in self._threads)

    @property
    def failed(self) -> list[InstallStep]:
        return [step for step in self.snapshot() if step.status == "failed"]

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def _step(self, key: str) -> InstallStep:
        return next(step for step in self.steps if step.key == key)

    def _update(self, key: str, **changes: Any) -> None:
        with self._lock:
            for name, value in changes.items():
                setattr(self._step(key), name, value)

    def _progress(self, key: str) -> Callable[[int, int], None]:
        def callback(done: int, total: int) -> None:
            if self._cancel.is_set():
                raise InstallCancelled()
            self._update(key, done=done, total=total)
        return callback

    # ---- work
    def _run_lane(self, keys: list[str]) -> None:
        for key in keys:
            if self._cancel.is_set():
                self._update(key, status="skipped", detail="cancelled")
                continue
            self._update(key, status="running", started=time.monotonic())
            try:
                status, detail = getattr(self, f"_do_{key}")()
            except InstallCancelled:
                status, detail = "skipped", "cancelled; a partial download can be resumed"
            except (provisioning.ProvisionError, model_hub.HubError, OSError) as exc:
                status, detail = "failed", str(exc)
            except Exception as exc:  # a broken step must never hide the others
                status, detail = "failed", f"{type(exc).__name__}: {exc}"
            self._update(key, status=status, detail=detail)

    def _do_engine(self) -> tuple[str, str]:
        step = provisioning.ensure_engine(report=lambda _msg: None, progress=self._progress("engine"))
        if step.status == "failed":
            raise provisioning.ProvisionError(step.detail)
        return "done", "ready" if step.status == "ready" else "installed"

    def _do_model(self) -> tuple[str, str]:
        assert self.model is not None
        path = model_hub.download(self.model, progress=self._progress("model"))
        remember_native_model(path.name)
        return "done", path.name

    def _do_extras(self) -> tuple[str, str]:
        if not provisioning.auto_enabled():
            return "skipped", "automatic installs are turned off"
        failures = []
        for extra in ("web", "documents", "pro"):
            if self._cancel.is_set():
                raise InstallCancelled()
            step = provisioning.ensure_extra(extra, report=lambda _msg: None)
            if step.status == "failed":
                failures.append(extra)
        if failures:
            return "failed", "could not install: " + ", ".join(failures)
        return "done", "ready"

    def _do_search(self) -> tuple[str, str]:
        if not provisioning.auto_enabled():
            return "skipped", "automatic installs are turned off"
        step = provisioning.ensure_searxng(report=lambda _msg: None)
        if step.status in {"ready", "started"}:
            return "done", step.detail
        # Search is optional: GENESIS works offline without it.
        return "skipped", step.detail
