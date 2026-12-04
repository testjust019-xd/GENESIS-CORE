"""Unified messaging bridge API for Telegram, WhatsApp, Discord, Matrix, Slack, Signal, SMS, and Email."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from genesis_core.messaging import (
    IncomingMessage,
    MessagingBridge,
    MessagingError,
    TelegramAdapter,
    WhatsAppCloudAdapter,
)


class ChannelConfigInput(BaseModel):
    enabled: bool | None = None
    allow_all: bool | None = None
    allowed_users: list[str] | None = None
    config: dict[str, Any] | None = None


class InboundMessageInput(BaseModel):
    chat_id: str = Field(..., min_length=1, max_length=200)
    user_id: str = Field(..., min_length=1, max_length=200)
    text: str = Field(..., min_length=1, max_length=64000)
    username: str = Field(default="", max_length=120)
    message_id: str | None = Field(default=None, max_length=200)
    metadata: dict[str, Any] = Field(default_factory=dict)


def build_router(
    bridge: MessagingBridge | None = None,
    telegram_adapter: TelegramAdapter | None = None,
    whatsapp_adapter: WhatsAppCloudAdapter | None = None,
) -> APIRouter:
    """Build `/api/messaging` endpoints backed by ``bridge``."""
    br = bridge or MessagingBridge()
    tg = telegram_adapter or TelegramAdapter()
    wa = whatsapp_adapter or WhatsAppCloudAdapter()
    router = APIRouter(prefix="/api/messaging", tags=["messaging"])

    @router.get("/channels")
    def list_channels() -> dict:
        return {"channels": br.list_channels()}

    @router.put("/channels/{platform}")
    def configure_channel(platform: str, payload: ChannelConfigInput) -> dict:
        try:
            channel = br.configure_channel(
                platform,
                enabled=payload.enabled,
                allowed_users=payload.allowed_users,
                allow_all=payload.allow_all,
                config=payload.config,
            )
        except MessagingError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"channel": channel}

    @router.get("/threads")
    def list_threads(platform: str | None = None) -> dict:
        try:
            return {"threads": br.list_threads(platform=platform)}
        except MessagingError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @router.post("/inbound/{platform}")
    def inbound_generic(platform: str, payload: InboundMessageInput) -> dict:
        """Universal inbound endpoint for any external bridge (Discord, Matrix, Slack, Signal, SMS, Baileys, etc.)."""
        try:
            outgoing = br.handle_incoming(
                IncomingMessage(
                    platform=platform,
                    chat_id=payload.chat_id,
                    user_id=payload.user_id,
                    text=payload.text,
                    username=payload.username,
                    message_id=payload.message_id,
                    metadata=payload.metadata,
                )
            )
        except MessagingError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if outgoing.blocked:
            raise HTTPException(status_code=403, detail=outgoing.text)
        return outgoing.to_dict()

    @router.post("/webhook/telegram")
    async def telegram_webhook(request: Request) -> dict:
        payload = await request.json()
        incoming = tg.parse_update(payload)
        if incoming is None:
            return {"ok": True, "ignored": True}
        outgoing = br.handle_incoming(incoming)
        if not outgoing.blocked and tg.token:
            tg.send(outgoing)
        return {"ok": True, "blocked": outgoing.blocked, "session_id": outgoing.session_id}

    @router.get("/webhook/whatsapp")
    def whatsapp_verify(
        hub_mode: str | None = Query(default=None, alias="hub.mode"),
        hub_verify_token: str | None = Query(default=None, alias="hub.verify_token"),
        hub_challenge: str | None = Query(default=None, alias="hub.challenge"),
    ) -> PlainTextResponse:
        try:
            challenge = wa.verify_challenge(hub_mode, hub_verify_token, hub_challenge)
        except MessagingError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        return PlainTextResponse(challenge)

    @router.post("/webhook/whatsapp")
    async def whatsapp_webhook(request: Request) -> dict:
        payload = await request.json()
        processed = []
        for incoming in wa.parse_webhook(payload):
            outgoing = br.handle_incoming(incoming)
            if not outgoing.blocked and wa.access_token and wa.phone_number_id:
                wa.send(outgoing)
            processed.append({"chat_id": incoming.chat_id, "blocked": outgoing.blocked, "session_id": outgoing.session_id})
        return {"ok": True, "processed": processed}

    return router
