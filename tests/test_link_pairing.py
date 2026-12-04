import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from genesis_core import cli
from genesis_core.link_pairing import (
    GenesisLinkManager,
    LinkError,
    format_pairing_code,
    normalize_pairing_code,
    parse_pairing_link,
)
from genesis_core.web_link import build_router


def test_pairing_code_and_link_parsing():
    raw = "abcd2345efgh6789jklmnpqr"
    assert normalize_pairing_code(raw.lower()) == raw.upper()
    formatted = format_pairing_code(raw)
    assert formatted == "ABCD-2345-EFGH-6789-JKLM-NPQR"
    url, code = parse_pairing_link(f"genesis-link://pair?code={formatted}&url=http%3A%2F%2F127.0.0.1%3A8765")
    assert url == "http://127.0.0.1:8765"
    assert code == raw.upper()

    for bad in ("too-short", "genesis-link://other?code=123", "genesis-link://pair?url=http://x"):
        with pytest.raises(LinkError):
            parse_pairing_link(bad)


def test_host_pairing_redemption_auth_and_revocation(tmp_path):
    mgr = GenesisLinkManager(database_path=tmp_path / "host.db")
    pairing = mgr.create_pairing(host_name="Workstation", host_url="http://127.0.0.1:8765", ttl_seconds=300)
    assert len(normalize_pairing_code(pairing["code"])) == 24
    assert "genesis-link://pair" in pairing["pairing_uri"]

    # Version mismatch rejected
    with pytest.raises(LinkError, match="matching Link versions"):
        mgr.complete_pairing(pairing["code"], device_name="Phone", protocol_version=99)

    redeemed = mgr.complete_pairing(pairing["code"], device_name="Pixel Phone")
    assert redeemed["host_name"] == "Workstation"
    token = redeemed["token"]
    device_id = redeemed["device"]["id"]

    # Single-use enforcement
    with pytest.raises(LinkError, match="already been used"):
        mgr.complete_pairing(pairing["code"], device_name="Another")

    # Token authentication works
    authed = mgr.authenticate_device(token)
    assert authed["id"] == device_id
    assert authed["device_name"] == "Pixel Phone"

    # Revocation invalidates token
    assert mgr.revoke_device(device_id) is True
    with pytest.raises(LinkError, match="no longer recognizes"):
        mgr.authenticate_device(token)


def test_client_host_end_to_end_over_api(tmp_path):
    host_mgr = GenesisLinkManager(database_path=tmp_path / "host.db")
    app = FastAPI()
    app.include_router(
        build_router(
            host_mgr,
            models_fn=lambda: [{"provider": "ollama", "name": "qwen2.5:3b"}],
            chat_fn=lambda msgs, model: {"content": f"echo:{msgs[-1]['content']}", "provider": "ollama", "model": model or "qwen2.5:3b"},
        )
    )
    host_client = TestClient(app)

    def bridge_http(url, method="GET", payload=None, headers=None, timeout=15.0):
        path = "/" + url.split("://", 1)[1].split("/", 1)[1]
        resp = host_client.request(method, path, json=payload, headers=headers or {})
        return resp.status_code, resp.json()

    client_mgr = GenesisLinkManager(database_path=tmp_path / "client.db", http_client=bridge_http)

    # Host creates pairing link
    created = host_client.post("/api/link/pairings", json={"host_name": "MyPC", "host_url": "http://192.168.1.50:8765"})
    assert created.status_code == 200
    pairing = created.json()["pairing"]

    # Client pairs using the pairing URI
    host = client_mgr.pair_with_host(pairing["pairing_uri"], device_name="MyPhone")
    assert host["name"] == "MyPC"
    assert host["status"] == "online"
    assert host["models"] == [{"provider": "ollama", "name": "qwen2.5:3b"}]

    # Client sends chat request through paired host
    reply = client_mgr.chat_via_host(host["id"], [{"role": "user", "content": "salut"}])
    assert reply["content"] == "echo:salut"
    assert reply["model"] == "qwen2.5:3b"

    # Host lists and revokes device
    devices = host_client.get("/api/link/devices").json()["devices"]
    assert len(devices) == 1
    del_resp = host_client.delete(f"/api/link/devices/{devices[0]['id']}")
    assert del_resp.status_code == 200

    # Client refresh now reports revoked
    with pytest.raises(LinkError, match="no longer recognizes"):
        client_mgr.refresh_host_models(host["id"])
    assert client_mgr.get_host(host["id"])["status"] == "revoked"
    assert client_mgr.remove_host(host["id"]) is True


def test_cli_link_commands(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("GENESIS_HOME", str(tmp_path))
    assert cli.main(["link", "code", "--name", "DeskPC", "--url", "http://127.0.0.1:8765"]) == 0
    out = capsys.readouterr().out
    assert "Pairing code:" in out
    assert "genesis-link://pair" in out

    assert cli.main(["link", "devices"]) == 0
    assert "No devices paired" in capsys.readouterr().out

    assert cli.main(["link", "hosts"]) == 0
    assert "No linked remote hosts" in capsys.readouterr().out
