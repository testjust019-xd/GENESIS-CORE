"""GENESIS Link API: device pairing and remote model sharing."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from dataclasses import replace

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

from genesis_core import model_hub
from genesis_core.adapters import ModelError, create_chat_adapter, load_model_config
from genesis_core.link_pairing import GenesisLinkManager, LINK_PROTOCOL_VERSION, LinkError
from genesis_core.models import discover_runtimes


class CreatePairingInput(BaseModel):
    host_name: str | None = Field(default=None, max_length=80)
    host_url: str | None = Field(default=None, max_length=240)
    ttl_seconds: int = Field(default=300, ge=30, le=3600)


class RedeemPairingInput(BaseModel):
    code: str = Field(..., min_length=6, max_length=300)
    device_name: str = Field(default="Remote Device", max_length=80)
    protocol_version: int = LINK_PROTOCOL_VERSION


class PairHostInput(BaseModel):
    code_or_link: str = Field(..., min_length=6, max_length=400)
    base_url: str | None = Field(default=None, max_length=240)
    device_name: str | None = Field(default=None, max_length=80)


class LinkChatMessage(BaseModel):
    role: str = Field(..., pattern="^(system|user|assistant)$")
    content: str = Field(..., min_length=1, max_length=64000)


class LinkChatInput(BaseModel):
    messages: list[LinkChatMessage] = Field(..., min_length=1, max_length=100)
    model: str | None = Field(default=None, max_length=200)


def _extract_bearer(authorization: str | None, x_link_token: str | None) -> str | None:
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return x_link_token.strip() if x_link_token else None


def build_router(
    manager: GenesisLinkManager | None = None,
    chat_fn: Callable[[list[dict[str, str]], str | None], dict[str, Any]] | None = None,
    models_fn: Callable[[], list[dict[str, Any]]] | None = None,
) -> APIRouter:
    """Build `/api/link` endpoints backed by ``manager``."""
    mgr = manager or GenesisLinkManager()
    router = APIRouter(prefix="/api/link", tags=["link"])

    def _default_models() -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for runtime in discover_runtimes():
            if runtime.available:
                for name in runtime.models:
                    items.append({"provider": runtime.provider, "name": name})
        for path in model_hub.installed_models():
            items.append({"provider": "native_gguf", "name": path.name})
        return items

    def _default_chat(messages: list[dict[str, str]], model: str | None) -> dict[str, Any]:
        config = load_model_config()
        if model:
            config = replace(config, name=model)
        reply = create_chat_adapter(config).chat(messages)
        return {
            "content": reply.content,
            "provider": reply.provider,
            "model": reply.model,
        }

    # ---- Host endpoints
    @router.post("/pairings")
    def create_pairing(payload: CreatePairingInput) -> dict:
        return {"pairing": mgr.create_pairing(host_name=payload.host_name, host_url=payload.host_url, ttl_seconds=payload.ttl_seconds)}

    @router.post("/pair")
    def redeem_pairing(payload: RedeemPairingInput) -> dict:
        try:
            return mgr.complete_pairing(
                payload.code,
                device_name=payload.device_name,
                protocol_version=payload.protocol_version,
            )
        except LinkError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    @router.get("/devices")
    def list_devices() -> dict:
        return {"devices": mgr.list_devices()}

    @router.delete("/devices/{device_id}")
    def revoke_device(device_id: str) -> dict:
        revoked = mgr.revoke_device(device_id)
        if not revoked:
            raise HTTPException(status_code=404, detail=f"Linked device '{device_id}' not found.")
        return {"revoked": True, "device_id": device_id}

    @router.get("/models")
    def host_models(
        authorization: str | None = Header(default=None),
        x_genesis_link_token: str | None = Header(default=None),
    ) -> dict:
        try:
            device = mgr.authenticate_device(_extract_bearer(authorization, x_genesis_link_token))
        except LinkError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
        loader = models_fn or _default_models
        return {"device": device, "models": loader()}

    @router.post("/chat")
    def host_chat(
        payload: LinkChatInput,
        authorization: str | None = Header(default=None),
        x_genesis_link_token: str | None = Header(default=None),
    ) -> dict:
        try:
            device = mgr.authenticate_device(_extract_bearer(authorization, x_genesis_link_token))
        except LinkError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
        runner = chat_fn or _default_chat
        msgs = [{"role": m.role, "content": m.content} for m in payload.messages]
        try:
            reply = runner(msgs, payload.model)
        except ModelError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return {"device_id": device["id"], **reply}

    # ---- Client endpoints
    @router.get("/hosts")
    def list_hosts() -> dict:
        return {"hosts": mgr.list_hosts()}

    @router.post("/hosts/pair")
    def pair_host(payload: PairHostInput) -> dict:
        try:
            host = mgr.pair_with_host(
                payload.code_or_link,
                base_url=payload.base_url,
                device_name=payload.device_name,
            )
        except LinkError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
        return {"host": host}

    @router.post("/hosts/{host_id}/refresh")
    def refresh_host(host_id: str) -> dict:
        try:
            host = mgr.refresh_host_models(host_id)
        except LinkError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
        return {"host": host}

    @router.delete("/hosts/{host_id}")
    def remove_host(host_id: str) -> dict:
        removed = mgr.remove_host(host_id)
        if not removed:
            raise HTTPException(status_code=404, detail=f"Linked host '{host_id}' not found.")
        return {"removed": True, "host_id": host_id}

    return router
