"""Studio routes for browsing the workspace and previewing file changes."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from genesis_core import workspace_view


class DiffInput(BaseModel):
    path: str = Field(max_length=500)
    content: str = Field(max_length=262144)


def build_router(root: Path) -> APIRouter:
    router = APIRouter(prefix="/api/workspace", tags=["workspace"])

    def guarded(fn, *args):
        try:
            return fn(root, *args)
        except workspace_view.WorkspaceError as exc:
            raise HTTPException(status_code=exc.status, detail=exc.message) from exc

    @router.get("/tree")
    def tree(path: str = "") -> dict:
        return guarded(workspace_view.tree, path)

    @router.get("/file")
    def file(path: str) -> dict:
        return guarded(workspace_view.read_file, path)

    @router.post("/diff")
    def diff(payload: DiffInput) -> dict:
        return guarded(workspace_view.diff, payload.path, payload.content)

    return router
