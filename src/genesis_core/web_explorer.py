"""Studio routes for Explorer: status, topics, inbox, budgets, audit and the idle worker."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from genesis_core import explorer, setup_core
from genesis_core.config import read_settings


class Activity:
    """When the user last talked to GENESIS; Explorer only works after a quiet period."""

    def __init__(self) -> None:
        self.last = time.time()

    def touch(self) -> None:
        self.last = time.time()


class TopicInput(BaseModel):
    title: str = Field(max_length=120)
    query: str = Field(max_length=300)
    kind: str = "custom"
    sources: list[str] = Field(default_factory=lambda: ["web"], max_length=3)


class TopicToggle(BaseModel):
    enabled: bool


class BudgetsInput(BaseModel):
    max_runs_per_day: int | None = None
    max_results_per_run: int | None = None
    min_minutes_between_runs: int | None = None
    idle_minutes: int | None = None


class PauseInput(BaseModel):
    paused: bool


class RunInput(BaseModel):
    topic_id: str | None = None


class DecisionInput(BaseModel):
    decision: str


class LevelInput(BaseModel):
    enabled: bool


def build_router(engine: explorer.ExplorerEngine, apply_profile: Callable[[dict[str, Any]], None] | None = None) -> APIRouter:
    router = APIRouter(prefix="/api/explorer", tags=["explorer"])
    running: dict[str, Any] = {"topic": None, "error": None}
    lock = threading.Lock()

    def guarded(fn, *args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except explorer.ExplorerError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.get("/state")
    def state() -> dict:
        engine.ensure_default_topics()
        settings = read_settings()
        return {
            "enabled": explorer.explorer_enabled(settings),
            "level": (settings.get("profile") or {}).get("autonomy", "careful") == "explorer",
            "paused": bool((settings.get("explorer") or {}).get("paused")),
            "budgets": explorer.explorer_budgets(settings),
            "runs_today": engine.runs_today(),
            "topics": engine.list_topics(),
            "pending": len(engine.inbox()),
            "running": running["topic"],
            "last_error": running["error"],
        }

    @router.post("/level")
    def level(payload: LevelInput) -> dict:
        """Switch the Explorer autonomy level on, or back to Trusted (same permissions)."""
        profile = read_settings().get("profile") or {}
        setup_core.save_profile(profile.get("name", ""), profile.get("heard_from"), "explorer" if payload.enabled else "trusted")
        if apply_profile:
            apply_profile(setup_core.permission_profile())
        return state()

    @router.post("/pause")
    def pause(payload: PauseInput) -> dict:
        explorer.set_paused(payload.paused)
        return state()

    @router.post("/budgets")
    def budgets(payload: BudgetsInput) -> dict:
        guarded(explorer.set_budgets, **{k: v for k, v in payload.model_dump().items() if v is not None})
        return state()

    @router.post("/topics")
    def add_topic(payload: TopicInput) -> dict:
        return {"topic": guarded(engine.add_topic, payload.title, payload.query, payload.kind, payload.sources)}

    @router.patch("/topics/{topic_id}")
    def toggle_topic(topic_id: str, payload: TopicToggle) -> dict:
        guarded(engine.set_topic_enabled, topic_id, payload.enabled)
        return {"ok": True}

    @router.delete("/topics/{topic_id}")
    def delete_topic(topic_id: str) -> dict:
        engine.delete_topic(topic_id)
        return {"ok": True}

    @router.post("/run")
    def run(payload: RunInput) -> dict:
        """Research one topic now, in the background (it can take a while on a small model)."""
        engine.ensure_default_topics()
        topic = guarded(engine._topic, payload.topic_id) if payload.topic_id else engine.due_topic() or engine.list_topics()[0]
        with lock:
            if running["topic"]:
                raise HTTPException(status_code=409, detail="A research run is already in progress.")
            running.update(topic=topic["title"], error=None)

        def work() -> None:
            try:
                engine.run_topic(topic["id"], manual=True)
            except (explorer.ExplorerError, explorer.Cancelled) as exc:
                running["error"] = str(exc) or "Cancelled"
            except Exception as exc:
                running["error"] = f"{type(exc).__name__}: {exc}"
            finally:
                running["topic"] = None

        threading.Thread(target=work, daemon=True).start()
        return {"started": True, "topic": topic["title"]}

    @router.get("/inbox")
    def inbox(status: str | None = "pending") -> dict:
        return {"notes": engine.inbox(None if status == "all" else status)}

    @router.post("/inbox/{item_id}")
    def decide(item_id: str, payload: DecisionInput) -> dict:
        if payload.decision not in {"approve", "reject"}:
            raise HTTPException(status_code=422, detail="Decision must be approve or reject.")
        return guarded(engine.decide, item_id, payload.decision == "approve")

    @router.get("/audit")
    def audit(limit: int = 60) -> dict:
        return {"entries": engine.audit.list(limit)}

    return router
