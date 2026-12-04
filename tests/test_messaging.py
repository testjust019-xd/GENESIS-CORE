import asyncio
import json

import pytest

from genesis_core import cli
from genesis_core.messaging import (
    IncomingMessage,
    MessagingBridge,
    TelegramAdapter,
    WhatsAppCloudAdapter,
    split_message,
)
from genesis_core.state import StateStore
from genesis_core.web_messaging import InboundMessageInput, build_router


def test_split_message_respects_limits():
    long_text = ("Bonjour GENESIS.\n\n" * 60).strip()
    chunks = split_message(long_text, max_length=200)
    assert len(chunks) > 1
    assert all(len(c) <= 200 for c in chunks)
    assert " ".join(chunks).replace("\n\n", " ").startswith("Bonjour GENESIS.")


def test_bridge_allowlist_sessions_and_commands(tmp_path):
    store = StateStore(tmp_path / "genesis.db")
    bridge = MessagingBridge(store=store, reply_fn=lambda sid, text: f"reply:{text}")

    # Fail-closed when channel is disabled / user not in allowlist
    blocked = bridge.handle_incoming(IncomingMessage("telegram", "chat1", "user1", "salut"))
    assert blocked.blocked is True

    bridge.allow_user("telegram", "user1")
    out1 = bridge.handle_incoming(IncomingMessage("telegram", "chat1", "user1", "salut", username="fidel"))
    assert out1.blocked is False
    assert out1.text == "reply:salut"
    sid1 = out1.session_id

    # Same chat reuses same StateStore session
    out2 = bridge.handle_incoming(IncomingMessage("telegram", "chat1", "user1", "ca va"))
    assert out2.session_id == sid1
    assert len(store.list_messages(sid1)) == 4

    # /status and /help work without calling reply_fn
    status = bridge.handle_incoming(IncomingMessage("telegram", "chat1", "user1", "/status"))
    assert sid1 in status.text
    help_msg = bridge.handle_incoming(IncomingMessage("telegram", "chat1", "user1", "/help"))
    assert "/new" in help_msg.text

    # /new creates a fresh session
    new_msg = bridge.handle_incoming(IncomingMessage("telegram", "chat1", "user1", "/new Mon Sujet"))
    assert new_msg.session_id != sid1
    assert store.get_session(new_msg.session_id)["title"] == "Mon Sujet"


def test_telegram_adapter_poll_and_send(tmp_path):
    store = StateStore(tmp_path / "genesis.db")
    bridge = MessagingBridge(store=store, reply_fn=lambda sid, text: f"tg:{text}")
    bridge.allow_user("telegram", "42")

    sent_calls = []

    def fake_http(url, method="GET", payload=None, headers=None, timeout=20.0):
        if url.endswith("/getUpdates"):
            return 200, {
                "ok": True,
                "result": [
                    {
                        "update_id": 100,
                        "message": {
                            "message_id": 7,
                            "from": {"id": 42, "username": "fidel"},
                            "chat": {"id": 42},
                            "text": "hello telegram",
                        },
                    }
                ],
            }
        if url.endswith("/sendMessage"):
            sent_calls.append(payload)
            return 200, {"ok": True, "result": {"message_id": 8}}
        raise AssertionError(f"Unexpected URL: {url}")

    adapter = TelegramAdapter(token="123:ABC", http_client=fake_http)
    next_offset = adapter.poll_once(bridge, offset=0)
    assert next_offset == 101
    assert sent_calls == [{"chat_id": "42", "text": "tg:hello telegram"}]


def test_whatsapp_cloud_adapter_and_web_endpoints(tmp_path):
    fastapi = pytest.importorskip("fastapi")
    store = StateStore(tmp_path / "genesis.db")
    bridge = MessagingBridge(store=store, reply_fn=lambda sid, text: f"ok:{text}")
    bridge.allow_user("discord", "disc-1")
    bridge.allow_user("whatsapp", "33600000000")

    wa_sent = []

    def fake_wa_http(url, method="GET", payload=None, headers=None, timeout=20.0):
        wa_sent.append((url, payload))
        return 200, {"messages": [{"id": "wamid.1"}]}

    wa = WhatsAppCloudAdapter(
        access_token="wa-token",
        phone_number_id="12345",
        verify_token="my-secret",
        http_client=fake_wa_http,
    )
    tg = TelegramAdapter(token="", http_client=lambda *a, **k: (200, {"ok": True}))

    router = build_router(bridge=bridge, telegram_adapter=tg, whatsapp_adapter=wa)
    routes = {(next(iter(r.methods)), r.path): r.endpoint for r in router.routes}

    # Generic inbound for Discord/Matrix/Slack/Signal/SMS
    r_ok = routes[("POST", "/api/messaging/inbound/{platform}")](
        platform="discord",
        payload=InboundMessageInput(chat_id="c1", user_id="disc-1", text="ping"),
    )
    assert r_ok["text"] == "ok:ping"

    with pytest.raises(fastapi.HTTPException) as r_deny:
        routes[("POST", "/api/messaging/inbound/{platform}")](
            platform="discord",
            payload=InboundMessageInput(chat_id="c1", user_id="stranger", text="ping"),
        )
    assert r_deny.value.status_code == 403

    # WhatsApp webhook challenge
    r_chal = routes[("GET", "/api/messaging/webhook/whatsapp")](
        hub_mode="subscribe",
        hub_verify_token="my-secret",
        hub_challenge="9999",
    )
    assert r_chal.body == b"9999"

    # WhatsApp inbound message
    wa_payload = {
        "entry": [{
            "changes": [{
                "value": {
                    "contacts": [{"wa_id": "33600000000", "profile": {"name": "Fidel"}}],
                    "messages": [{"id": "m1", "from": "33600000000", "type": "text", "text": {"body": "salut wa"}}],
                }
            }]
        }]
    }

    class FakeReq:
        async def json(self):
            return wa_payload

    r_wa = asyncio.run(routes[("POST", "/api/messaging/webhook/whatsapp")](FakeReq()))
    assert r_wa["ok"] is True
    assert r_wa["processed"][0]["blocked"] is False
    assert wa_sent[0][1]["to"] == "33600000000"
    assert wa_sent[0][1]["text"]["body"] == "ok:salut wa"

    # Channel config & threads listing
    assert len(routes[("GET", "/api/messaging/channels")]()["channels"]) == 2
    assert len(routes[("GET", "/api/messaging/threads")]()["threads"]) == 2


def test_cli_messaging_commands(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("GENESIS_HOME", str(tmp_path))
    assert cli.main(["messaging", "allow", "telegram", "12345"]) == 0
    assert "telegram: enabled=True" in capsys.readouterr().out

    assert cli.main(["messaging", "status"]) == 0
    out = capsys.readouterr().out
    assert "telegram" in out and "ON" in out

    assert cli.main(["messaging", "disable", "telegram"]) == 0
    assert "disabled" in capsys.readouterr().out
