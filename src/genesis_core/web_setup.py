"""First-run setup API for Studio: same questions, models and install job as the terminal app."""

from __future__ import annotations

import random
import threading
from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from genesis_core import model_hub, setup_core
from genesis_core.config import read_settings
from genesis_core.hardware import inspect_hardware

_lock = threading.Lock()
_job: setup_core.InstallJob | None = None


class ProfileInput(BaseModel):
    name: str = Field(default="", max_length=80)
    heard_from: str | None = None
    autonomy: str = "careful"


class InstallInput(BaseModel):
    model: str | None = None
    with_search: bool = True


def build_router(apply_profile: Callable[[dict[str, Any]], None] | None = None) -> APIRouter:
    """``apply_profile`` receives the new permission profile so a running Studio uses it at once."""
    router = APIRouter(prefix="/api/setup", tags=["setup"])

    @router.get("/state")
    def state() -> dict:
        settings = read_settings()
        memory = inspect_hardware().get("memory_total_bytes")
        recommended = model_hub.recommend(memory)
        installed = {path.name for path in model_hub.installed_models()}
        return {
            "needed": setup_core.setup_needed(settings),
            "profile": settings.get("profile") or {},
            "heard_from": [{"key": k, "label": v} for k, v in setup_core.HEARD_FROM],
            "autonomy": [{"key": k, "label": v, "text": t} for k, v, t in setup_core.AUTONOMY],
            "plugins": [{"key": k, "label": v, "text": t, "available": False} for k, v, t in setup_core.PLUGINS],
            "models": [{
                "key": m.key, "title": m.title, "size_gb": m.size_gb, "min_ram_gb": m.min_ram_gb, "note": m.note,
                "fit": setup_core.model_fit(m, memory), "recommended": m.key == recommended.key,
                "installed": m.filename in installed,
            } for m in model_hub.CATALOG],
            "memory_gb": round(memory / model_hub.GB, 1) if memory else None,
        }

    @router.post("/profile")
    def profile(payload: ProfileInput) -> dict:
        try:
            setup_core.save_profile(payload.name, payload.heard_from, payload.autonomy)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if apply_profile:
            apply_profile(setup_core.permission_profile())
        return {"saved": True, "profile": read_settings().get("profile")}

    @router.post("/install")
    def install(payload: InstallInput) -> dict:
        global _job
        model = None
        if payload.model:
            try:
                model = model_hub.resolve_spec(payload.model)
            except model_hub.HubError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
        with _lock:
            if _job is not None and not _job.finished:
                raise HTTPException(status_code=409, detail="An installation is already running.")
            _job = setup_core.InstallJob(model=model, with_search=payload.with_search)
            _job.start()
        return {"started": True}

    @router.get("/install/status")
    def install_status() -> dict:
        job = _job
        if job is None:
            return {"running": False, "steps": [], "finished": False, "failed": [], "cancelled": False, "tip": None}
        steps = job.snapshot()
        return {
            "running": not job.finished,
            "finished": job.finished,
            "cancelled": job.cancelled,
            "failed": [step.key for step in steps if step.status == "failed"],
            "steps": [{"key": s.key, "label": s.label, "status": s.status, "detail": s.detail,
                       "done": s.done, "total": s.total} for s in steps],
            "tip": random.choice(setup_core.TIPS),
        }

    @router.post("/install/cancel")
    def install_cancel() -> dict:
        if _job is not None:
            _job.cancel()
        return {"cancelled": _job is not None}

    return router
