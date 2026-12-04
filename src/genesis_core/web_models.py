"""Model download, verification, and preparation API for GENESIS Studio."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from genesis_core import model_hub
from genesis_core.hardware import inspect_hardware
from genesis_core.model_manager import ModelDownloadManager, ModelManagerError


class DownloadRequest(BaseModel):
    spec: str = Field(..., min_length=1, max_length=240)
    sha256: str | None = Field(default=None, max_length=128)
    prepare: bool = True


class VerifyRequest(BaseModel):
    filename: str = Field(..., min_length=1, max_length=512)
    sha256: str | None = Field(default=None, max_length=128)
    strict_gguf: bool = True


def build_router(manager: ModelDownloadManager | None = None) -> APIRouter:
    """Build `/api/models` endpoints backed by ``manager``."""
    mgr = manager or ModelDownloadManager()
    router = APIRouter(prefix="/api/models", tags=["models"])

    @router.get("/catalog")
    def catalog() -> dict:
        memory = inspect_hardware().get("memory_total_bytes")
        recommended = model_hub.recommend(memory)
        installed_paths = model_hub.installed_models(mgr.models_directory)
        installed_names = {path.name for path in installed_paths}
        return {
            "catalog": [
                {
                    "key": item.key,
                    "title": item.title,
                    "repo": item.repo,
                    "filename": item.filename,
                    "size_gb": item.size_gb,
                    "min_ram_gb": item.min_ram_gb,
                    "note": item.note,
                    "recommended": item.key == recommended.key,
                    "installed": item.filename in installed_names,
                }
                for item in model_hub.CATALOG
            ],
            "installed": [
                {"filename": path.name, "path": str(path), "size_bytes": path.stat().st_size}
                for path in installed_paths
            ],
            "jobs": mgr.list_jobs(limit=20),
        }

    @router.get("/jobs")
    def list_jobs(status: str | None = None, limit: int = 50) -> dict:
        return {"jobs": mgr.list_jobs(status=status, limit=limit)}

    @router.get("/jobs/{job_id}")
    def get_job(job_id: str) -> dict:
        job = mgr.get_job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail=f"Model job '{job_id}' not found.")
        return {"job": job}

    @router.post("/download")
    def start_download(payload: DownloadRequest) -> dict:
        try:
            job = mgr.start_download(
                payload.spec,
                expected_sha256=payload.sha256,
                prepare=payload.prepare,
            )
        except ModelManagerError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"job": job}

    @router.post("/jobs/{job_id}/pause")
    def pause_job(job_id: str) -> dict:
        try:
            job = mgr.pause(job_id)
        except ModelManagerError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"job": job}

    @router.post("/jobs/{job_id}/resume")
    def resume_job(job_id: str) -> dict:
        try:
            job = mgr.resume(job_id)
        except ModelManagerError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"job": job}

    @router.post("/jobs/{job_id}/cancel")
    def cancel_job(job_id: str) -> dict:
        try:
            job = mgr.cancel(job_id)
        except ModelManagerError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"job": job}

    @router.delete("/jobs/{job_id}")
    def delete_job(job_id: str, remove_files: bool = False) -> dict:
        deleted = mgr.delete_job(job_id, remove_files=remove_files)
        if not deleted:
            raise HTTPException(status_code=404, detail=f"Model job '{job_id}' not found.")
        return {"deleted": True, "job_id": job_id}

    @router.post("/verify")
    def verify_model(payload: VerifyRequest) -> dict:
        try:
            report = mgr.verify_installed(
                payload.filename,
                expected_sha256=payload.sha256,
                strict_gguf=payload.strict_gguf,
            )
        except ModelManagerError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"report": report}

    return router
