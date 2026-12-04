"""HTTP-level regression tests for the FastAPI routers.

These tests intentionally exercise ASGI routing instead of calling endpoint
functions directly, so validation, serialization, headers, and status codes
are covered without binding a real network port.
"""
import asyncio

import httpx
import pytest
from fastapi import FastAPI

from genesis_core.link_pairing import GenesisLinkManager
from genesis_core.messaging import MessagingBridge
from genesis_core.state import StateStore
from genesis_core.web_link import build_router as build_link_router
from genesis_core.web_messaging import build_router as build_messaging_router
from genesis_core.web_models import build_router as build_models_router
from genesis_core.model_manager import ModelDownloadManager


def request(app, method, path, **kwargs):
    async def send():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            return await client.request(method, path, **kwargs)

    return asyncio.run(send())


def test_link_pairing_and_authenticated_api_over_http(tmp_path):
    manager = GenesisLinkManager(database_path=tmp_path / "link.db")
    app = FastAPI()
    app.include_router(
        build_link_router(
            manager,
            models_fn=lambda: [{"provider": "ollama", "name": "qwen2.5:3b"}],
            chat_fn=lambda messages, model: {
                "content": "echo:" + messages[-1]["content"],
                "provider": "ollama",
                "model": model or "qwen2.5:3b",
            },
        )
    )

    created = request(
        app,
        "POST",
        "/api/link/pairings",
        json={"host_name": "Test PC", "host_url": "http://localhost:8765"},
    )
    assert created.status_code == 200
    pairing = created.json()["pairing"]

    redeemed = request(
        app,
        "POST",
        "/api/link/pair",
        json={"code": pairing["code"], "device_name": "Test phone"},
    )
    assert redeemed.status_code == 200
    token = redeemed.json()["token"]

    unauthorized = request(app, "GET", "/api/link/models")
    assert unauthorized.status_code == 401

    models = request(
        app,
        "GET",
        "/api/link/models",
        headers={"Authorization": "Bearer " + token},
    )
    assert models.status_code == 200
    assert models.json()["models"][0]["name"] == "qwen2.5:3b"

    chat = request(
        app,
        "POST",
        "/api/link/chat",
        headers={"Authorization": "Bearer " + token},
        json={"messages": [{"role": "user", "content": "salut"}]},
    )
    assert chat.status_code == 200
    assert chat.json()["content"] == "echo:salut"

    invalid = request(app, "POST", "/api/link/chat", json={"messages": []})
    assert invalid.status_code == 422

    devices = request(app, "GET", "/api/link/devices")
    device_id = devices.json()["devices"][0]["id"]
    revoked = request(app, "DELETE", f"/api/link/devices/{device_id}")
    assert revoked.status_code == 200
    assert request(
        app,
        "GET",
        "/api/link/models",
        headers={"Authorization": "Bearer " + token},
    ).status_code == 401


def test_messaging_routes_validate_and_serialize_http_requests(tmp_path):
    store = StateStore(tmp_path / "messaging.db")
    bridge = MessagingBridge(store=store, reply_fn=lambda session_id, text: "reply:" + text)
    bridge.allow_user("discord", "allowed-user")
    app = FastAPI()
    app.include_router(build_messaging_router(bridge=bridge))

    accepted = request(
        app,
        "POST",
        "/api/messaging/inbound/discord",
        json={"chat_id": "chat-1", "user_id": "allowed-user", "text": "hello"},
    )
    assert accepted.status_code == 200
    assert accepted.json()["text"] == "reply:hello"

    blocked = request(
        app,
        "POST",
        "/api/messaging/inbound/discord",
        json={"chat_id": "chat-1", "user_id": "unknown-user", "text": "hello"},
    )
    assert blocked.status_code == 403
    assert blocked.json()["detail"]

    invalid = request(
        app,
        "POST",
        "/api/messaging/inbound/discord",
        json={"chat_id": "", "user_id": "allowed-user", "text": "hello"},
    )
    assert invalid.status_code == 422

    channels = request(app, "GET", "/api/messaging/channels")
    assert channels.status_code == 200
    assert "channels" in channels.json()


def test_model_routes_return_http_status_and_json(tmp_path):
    manager = ModelDownloadManager(
        database_path=tmp_path / "models.db",
        models_directory=tmp_path / "models",
    )
    app = FastAPI()
    app.include_router(build_models_router(manager))

    missing = request(app, "GET", "/api/models/jobs/no-such-job")
    assert missing.status_code == 404
    assert "not found" in missing.json()["detail"].lower()

    invalid_download = request(
        app,
        "POST",
        "/api/models/download",
        json={"spec": "not-a-real-model"},
    )
    assert invalid_download.status_code == 422

    invalid_verify = request(
        app,
        "POST",
        "/api/models/verify",
        json={"filename": ""},
    )
    assert invalid_verify.status_code == 422

    jobs = request(app, "GET", "/api/models/jobs")
    assert jobs.status_code == 200
    assert jobs.json()["jobs"] == []
