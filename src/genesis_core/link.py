"""GENESIS Link: use a model running on your computer from another device on the same network.

The computer runs ``genesis link host``; the phone runs the ``genesis link join``
command it prints. Every chat request carries a random key. Traffic is plain HTTP,
so this is meant for a Wi-Fi network you trust, never for the open internet.
"""

from __future__ import annotations

import ipaddress
import json
import os
import secrets
import socket
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from genesis_core.config import read_settings, write_settings

DEFAULT_PORT = 8777


class LinkError(RuntimeError):
    """Raised when a link cannot be opened or joined."""


def lan_address() -> str:
    """This machine's address on the local network (no packet is sent)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.connect(("10.255.255.255", 1))
            return sock.getsockname()[0]
        except OSError:
            return "127.0.0.1"


def check_url(value: str) -> str:
    """Accept only plain addresses of a private network: the key travels unencrypted."""
    value = value.strip().rstrip("/")
    if "://" not in value:
        value = "http://" + value
    parsed = urlparse(value)
    try:
        address = ipaddress.ip_address(parsed.hostname or "")
        port = parsed.port
    except ValueError as exc:
        raise LinkError("Use the address printed by the computer, e.g. http://192.168.1.20:8777") from exc
    if parsed.scheme != "http" or not port or not (address.is_private or address.is_loopback):
        raise LinkError("GENESIS Link only connects to an address and port on your local network.")
    return f"http://{parsed.netloc}"


def _status(url: str, key: str | None, timeout: float) -> tuple[int, dict]:
    """HTTP status and body of a one-token chat request."""
    payload = {"messages": [{"role": "user", "content": "hi"}], "max_tokens": 1, "stream": False}
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    request = Request(url + "/v1/chat/completions", data=json.dumps(payload).encode(), headers=headers,
                      method="POST")
    try:
        with urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read(1_000_000).decode("utf-8", "replace"))
    except HTTPError as exc:
        return exc.code, {}
    except (URLError, OSError, TimeoutError, ValueError) as exc:
        raise LinkError(f"Cannot reach the computer at {url}: {exc}. Same Wi-Fi? Firewall open?") from exc


def join(url: str, key: str, timeout: float = 90.0) -> str:
    """Test the link, then make it the primary model. Returns the remote model name."""
    url = check_url(url)
    code, body = _status(url, key.strip(), timeout)
    if code in {401, 403}:
        raise LinkError("The computer refused this key. Copy the join command again.")
    if code != 200:
        raise LinkError(f"The computer answered with HTTP {code}.")
    name = Path(str(body.get("model") or "linked-model")).name
    settings = read_settings()
    previous = settings.get("model")
    if previous and not previous.get("link"):
        settings["model_before_link"] = previous
    settings["model"] = {"provider": "llama_cpp", "name": name, "base_url": url,
                         "api_key": key.strip(), "link": True}
    path = write_settings(settings)
    try:
        os.chmod(path, 0o600)  # the file now holds the link key
    except OSError:
        pass
    return name


def leave() -> bool:
    """Forget the link and restore the earlier model choice."""
    settings = read_settings()
    if not (settings.get("model") or {}).get("link"):
        return False
    settings.pop("model")
    previous = settings.pop("model_before_link", None)
    if previous:
        settings["model"] = previous
    write_settings(settings)
    return True


def pick_model(wanted: str | None = None) -> Path:
    from genesis_core.model_hub import installed_models, models_dir

    if wanted:
        for candidate in (Path(wanted).expanduser(), models_dir() / wanted):
            if candidate.is_file():
                return candidate
        raise LinkError(f"Model file not found: {wanted}")
    saved = (read_settings().get("native") or {}).get("file")
    if saved and (models_dir() / saved).is_file():
        return models_dir() / saved
    found = installed_models()
    if not found:
        raise LinkError("No downloaded model on this computer. Run `genesis` and install one first.")
    return found[-1]


def host(wanted: str | None = None, port: int = DEFAULT_PORT, runtime=None, wait=None,
         report=print) -> None:
    """Serve a local model to the network, protected by a one-session key, until Ctrl+C."""
    from genesis_core.native_runtime import NativeRuntime, log_dir

    model = pick_model(wanted)
    runtime = runtime or NativeRuntime()
    key = secrets.token_urlsafe(18)
    key_file = log_dir() / "link.key"
    key_file.unlink(missing_ok=True)
    with os.fdopen(os.open(key_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as handle:
        handle.write(key + "\n")
    try:
        report(f"Starting {model.name}…")
        runtime.start(model, context=8192, host="0.0.0.0", port=port, key_file=key_file)
        # Never leave an unprotected model open on the network.
        if _status(f"http://127.0.0.1:{port}", None, 60.0)[0] not in {401, 403}:
            raise LinkError("This llama.cpp version did not enforce the key. Update it and retry.")
        report("GENESIS Link is open. On the other device (same Wi-Fi), run:\n\n"
               f"  genesis link join http://{lan_address()}:{port} {key}\n\n"
               "Only share this on a network you trust. Ctrl+C closes the link.")
        try:
            if wait:
                wait()
            else:
                while runtime.running:
                    time.sleep(1)
                raise LinkError("The engine stopped. " + runtime.log_tail())
        except KeyboardInterrupt:
            report("\nLink closed.")
    finally:
        runtime.stop()
        key_file.unlink(missing_ok=True)
