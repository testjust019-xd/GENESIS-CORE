"""GENESIS Link: secure pairing between devices to share local models."""

from __future__ import annotations

import hashlib
import json
import secrets
import socket
import sqlite3
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, urlparse
from urllib.request import Request, urlopen

from genesis_core.state import default_database_path

LINK_PROTOCOL_VERSION = 1
_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


class LinkError(RuntimeError):
    """Raised when a GENESIS Link operation fails."""

    def __init__(self, message: str, code: str = "link_error", status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


def normalize_pairing_code(raw: str) -> str:
    """Strip hyphens/whitespace and uppercase a 24- or 36-character pairing code."""
    cleaned = "".join(ch for ch in raw.strip().upper() if ch.isalnum())
    if len(cleaned) not in {24, 36}:
        raise LinkError("Pairing code must be 24 or 36 alphanumeric characters.", code="invalid_code", status_code=422)
    return cleaned


def format_pairing_code(code: str) -> str:
    """Format a normalized pairing code into 4-character hyphenated groups."""
    cleaned = normalize_pairing_code(code)
    return "-".join(cleaned[i : i + 4] for i in range(0, len(cleaned), 4))


def parse_pairing_link(value: str) -> tuple[str | None, str]:
    """Parse either a ``genesis-link://pair?...`` URI or a raw pairing code."""
    raw = value.strip()
    if raw.lower().startswith("genesis-link://"):
        parsed = urlparse(raw)
        if parsed.netloc not in {"pair", ""}:
            raise LinkError("That link isn't a GENESIS Link pairing link.", code="invalid_link", status_code=422)
        params = parse_qs(parsed.query)
        code_vals = params.get("code") or []
        if not code_vals:
            raise LinkError("Pairing link is missing a code.", code="invalid_link", status_code=422)
        url_vals = params.get("url") or params.get("host") or []
        base_url = url_vals[0].rstrip("/") if url_vals else None
        return base_url, normalize_pairing_code(code_vals[0])
    return None, normalize_pairing_code(raw)


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _default_http_json(
    url: str,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 15.0,
) -> tuple[int, dict[str, Any]]:
    req_headers = {"Accept": "application/json", "User-Agent": "genesis-link"}
    if headers:
        req_headers.update(headers)
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        req_headers["Content-Type"] = "application/json"
    req = Request(url, data=data, headers=req_headers, method=method)
    try:
        with urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8") or "{}"
            return int(getattr(resp, "status", 200)), json.loads(raw)
    except HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace") if exc.fp else "{}"
        try:
            body = json.loads(raw) if raw else {}
        except ValueError:
            body = {"detail": raw}
        return int(exc.code), body
    except (URLError, TimeoutError, OSError) as exc:
        raise LinkError(f"Can't reach linked host: {exc}", code="unreachable", status_code=503) from exc


class GenesisLinkManager:
    """Manages host pairings, paired client devices, and linked remote hosts."""

    def __init__(
        self,
        database_path: str | Path | None = None,
        http_client: Callable[..., tuple[int, dict[str, Any]]] | None = None,
    ) -> None:
        self.database_path = Path(database_path) if database_path else default_database_path()
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._http = http_client or _default_http_json
        self._initialise()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _initialise(self) -> None:
        with self._connect() as db:
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS link_pairings (
                    id TEXT PRIMARY KEY,
                    code_hash TEXT NOT NULL UNIQUE,
                    formatted_code TEXT NOT NULL,
                    host_name TEXT NOT NULL,
                    host_url TEXT,
                    expires_at TEXT NOT NULL,
                    used_at TEXT,
                    created_at TEXT NOT NULL
                )
                """
            )
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS linked_devices (
                    id TEXT PRIMARY KEY,
                    device_name TEXT NOT NULL,
                    token_hash TEXT NOT NULL UNIQUE,
                    protocol_version INTEGER NOT NULL DEFAULT 1,
                    status TEXT NOT NULL DEFAULT 'active',
                    last_seen_at TEXT,
                    created_at TEXT NOT NULL
                )
                """
            )
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS linked_hosts (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    base_url TEXT NOT NULL,
                    token TEXT NOT NULL,
                    models_json TEXT NOT NULL DEFAULT '[]',
                    status TEXT NOT NULL DEFAULT 'online',
                    last_error TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )

    @staticmethod
    def _now_dt() -> datetime:
        return datetime.now(UTC)

    @classmethod
    def _now(cls) -> str:
        return cls._now_dt().isoformat()

    # ---- Host side: create pairings & authenticate devices
    def create_pairing(
        self,
        host_name: str | None = None,
        host_url: str | None = None,
        ttl_seconds: int = 300,
    ) -> dict[str, Any]:
        """Create a short-lived single-use pairing code and URI for this host."""
        ttl = max(30, min(int(ttl_seconds), 3600))
        raw_code = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(24))
        formatted = format_pairing_code(raw_code)
        now_dt = self._now_dt()
        expires_at = (now_dt + timedelta(seconds=ttl)).isoformat()
        pairing_id = uuid.uuid4().hex[:12]
        resolved_host = (host_name or socket.gethostname() or "GENESIS Host").strip()[:80]
        clean_url = host_url.strip().rstrip("/") if host_url else None

        with self._connect() as db:
            db.execute(
                """
                INSERT INTO link_pairings(id, code_hash, formatted_code, host_name, host_url, expires_at, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (pairing_id, _hash_token(raw_code), formatted, resolved_host, clean_url, expires_at, now_dt.isoformat()),
            )

        uri = f"genesis-link://pair?code={quote(formatted)}"
        if clean_url:
            uri += f"&url={quote(clean_url, safe='')}"
        return {
            "id": pairing_id,
            "code": formatted,
            "pairing_uri": uri,
            "host_name": resolved_host,
            "host_url": clean_url,
            "expires_at": expires_at,
            "ttl_seconds": ttl,
            "protocol_version": LINK_PROTOCOL_VERSION,
        }

    def complete_pairing(
        self,
        code_or_link: str,
        device_name: str = "Remote Device",
        protocol_version: int = LINK_PROTOCOL_VERSION,
    ) -> dict[str, Any]:
        """Redeem a pairing code and issue a bearer token for the remote device."""
        if int(protocol_version) != LINK_PROTOCOL_VERSION:
            raise LinkError(
                "GENESIS on your phone and computer need matching Link versions. Update the older one, then try again.",
                code="version_mismatch",
                status_code=426,
            )
        _, normalized = parse_pairing_link(code_or_link)
        code_hash = _hash_token(normalized)
        now_dt = self._now_dt()
        now_iso = now_dt.isoformat()

        with self._connect() as db:
            row = db.execute("SELECT * FROM link_pairings WHERE code_hash = ?", (code_hash,)).fetchone()
            if row is None:
                raise LinkError("That code doesn't look right. Check it and try again.", code="invalid_code", status_code=404)
            if row["used_at"] is not None:
                raise LinkError("That pairing code has already been used.", code="code_used", status_code=410)
            if datetime.fromisoformat(row["expires_at"]) < now_dt:
                raise LinkError("That code expired. Request a fresh code on your computer.", code="expired", status_code=410)

            token = secrets.token_urlsafe(32)
            device_id = uuid.uuid4().hex[:12]
            clean_device = device_name.strip()[:80] or "Remote Device"
            db.execute("UPDATE link_pairings SET used_at = ? WHERE id = ?", (now_iso, row["id"]))
            db.execute(
                """
                INSERT INTO linked_devices(id, device_name, token_hash, protocol_version, status, last_seen_at, created_at)
                VALUES (?, ?, ?, ?, 'active', ?, ?)
                """,
                (device_id, clean_device, _hash_token(token), LINK_PROTOCOL_VERSION, now_iso, now_iso),
            )

        return {
            "device": {
                "id": device_id,
                "device_name": clean_device,
                "status": "active",
                "protocol_version": LINK_PROTOCOL_VERSION,
                "created_at": now_iso,
            },
            "host_name": row["host_name"],
            "token": token,
            "protocol_version": LINK_PROTOCOL_VERSION,
        }

    def authenticate_device(self, token: str | None) -> dict[str, Any]:
        """Verify a bearer token from a linked device and update last_seen_at."""
        if not token or not token.strip():
            raise LinkError("Missing device link token.", code="unauthorized", status_code=401)
        token_hash = _hash_token(token.strip())
        now_iso = self._now()
        with self._connect() as db:
            row = db.execute("SELECT * FROM linked_devices WHERE token_hash = ?", (token_hash,)).fetchone()
            if row is None or row["status"] != "active":
                raise LinkError(
                    "This host no longer recognizes that device. Link it again.",
                    code="revoked",
                    status_code=401,
                )
            db.execute("UPDATE linked_devices SET last_seen_at = ? WHERE id = ?", (now_iso, row["id"]))
        return {
            "id": row["id"],
            "device_name": row["device_name"],
            "status": row["status"],
            "protocol_version": row["protocol_version"],
            "last_seen_at": now_iso,
            "created_at": row["created_at"],
        }

    def list_devices(self) -> list[dict[str, Any]]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT id, device_name, protocol_version, status, last_seen_at, created_at "
                "FROM linked_devices ORDER BY created_at DESC"
            ).fetchall()
        return [dict(row) for row in rows]

    def revoke_device(self, device_id: str) -> bool:
        with self._connect() as db:
            cursor = db.execute(
                "UPDATE linked_devices SET status = 'revoked' WHERE id = ? AND status != 'revoked'",
                (device_id,),
            )
        return cursor.rowcount > 0

    # ---- Client side: pair with a remote GENESIS host and use its models
    def pair_with_host(
        self,
        code_or_link: str,
        base_url: str | None = None,
        device_name: str | None = None,
    ) -> dict[str, Any]:
        """Pair this device with a remote GENESIS host and store credentials."""
        parsed_url, normalized_code = parse_pairing_link(code_or_link)
        target_url = (base_url or parsed_url or "").strip().rstrip("/")
        if not target_url.startswith(("http://", "https://")):
            raise LinkError("Host URL must start with http:// or https://.", code="invalid_url", status_code=422)

        client_name = (device_name or socket.gethostname() or "GENESIS Client").strip()[:80]
        status, body = self._http(
            f"{target_url}/api/link/pair",
            method="POST",
            payload={
                "code": normalized_code,
                "device_name": client_name,
                "protocol_version": LINK_PROTOCOL_VERSION,
            },
        )
        if status >= 400:
            detail = body.get("detail") or f"Pairing failed (HTTP {status})."
            raise LinkError(str(detail), code="pair_failed", status_code=status)

        token = body.get("token")
        if not token:
            raise LinkError("Host did not return an authentication token.", code="pair_failed", status_code=502)

        host_name = str(body.get("host_name") or target_url)
        host_id = uuid.uuid4().hex[:12]
        now_iso = self._now()
        with self._connect() as db:
            db.execute(
                """
                INSERT INTO linked_hosts(id, name, base_url, token, models_json, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, '[]', 'online', ?, ?)
                """,
                (host_id, host_name, target_url, token, now_iso, now_iso),
            )
        try:
            return self.refresh_host_models(host_id)
        except LinkError:
            return self.get_host(host_id)  # type: ignore[return-value]

    @staticmethod
    def _host_row_to_dict(row: sqlite3.Row | None, include_token: bool = False) -> dict[str, Any] | None:
        if row is None:
            return None
        data = dict(row)
        data["models"] = json.loads(data.pop("models_json", "[]") or "[]")
        if not include_token:
            data.pop("token", None)
        return data

    def list_hosts(self) -> list[dict[str, Any]]:
        with self._connect() as db:
            rows = db.execute("SELECT * FROM linked_hosts ORDER BY updated_at DESC").fetchall()
        return [item for row in rows if (item := self._host_row_to_dict(row)) is not None]

    def get_host(self, host_id: str, include_token: bool = False) -> dict[str, Any] | None:
        with self._connect() as db:
            row = db.execute("SELECT * FROM linked_hosts WHERE id = ?", (host_id,)).fetchone()
        return self._host_row_to_dict(row, include_token=include_token)

    def refresh_host_models(self, host_id: str) -> dict[str, Any]:
        host = self.get_host(host_id, include_token=True)
        if host is None:
            raise LinkError(f"Linked host '{host_id}' not found.", code="not_found", status_code=404)
        now_iso = self._now()
        try:
            status, body = self._http(
                f"{host['base_url']}/api/link/models",
                method="GET",
                headers={"Authorization": f"Bearer {host['token']}"},
            )
        except LinkError as exc:
            with self._connect() as db:
                db.execute(
                    "UPDATE linked_hosts SET status = 'offline', last_error = ?, updated_at = ? WHERE id = ?",
                    (str(exc), now_iso, host_id),
                )
            raise
        if status == 401:
            msg = f"{host['name']} no longer recognizes this device. Link it again."
            with self._connect() as db:
                db.execute(
                    "UPDATE linked_hosts SET status = 'revoked', last_error = ?, updated_at = ? WHERE id = ?",
                    (msg, now_iso, host_id),
                )
            raise LinkError(msg, code="revoked", status_code=401)
        if status >= 400:
            msg = str(body.get("detail") or f"Failed to refresh models (HTTP {status}).")
            with self._connect() as db:
                db.execute(
                    "UPDATE linked_hosts SET status = 'error', last_error = ?, updated_at = ? WHERE id = ?",
                    (msg, now_iso, host_id),
                )
            raise LinkError(msg, code="refresh_failed", status_code=status)

        models = body.get("models") or []
        with self._connect() as db:
            db.execute(
                "UPDATE linked_hosts SET models_json = ?, status = 'online', last_error = NULL, updated_at = ? WHERE id = ?",
                (json.dumps(models), now_iso, host_id),
            )
        return self.get_host(host_id)  # type: ignore[return-value]

    def chat_via_host(
        self,
        host_id: str,
        messages: list[dict[str, str]],
        model: str | None = None,
    ) -> dict[str, Any]:
        """Forward a chat request to a paired remote GENESIS host."""
        host = self.get_host(host_id, include_token=True)
        if host is None:
            raise LinkError(f"Linked host '{host_id}' not found.", code="not_found", status_code=404)
        payload: dict[str, Any] = {"messages": messages}
        if model:
            payload["model"] = model
        status, body = self._http(
            f"{host['base_url']}/api/link/chat",
            method="POST",
            payload=payload,
            headers={"Authorization": f"Bearer {host['token']}"},
            timeout=60.0,
        )
        if status == 401:
            raise LinkError(f"{host['name']} no longer recognizes this device. Link it again.", code="revoked", status_code=401)
        if status >= 400:
            raise LinkError(str(body.get("detail") or f"Remote chat failed (HTTP {status})."), code="remote_error", status_code=status)
        return body

    def remove_host(self, host_id: str) -> bool:
        with self._connect() as db:
            cursor = db.execute("DELETE FROM linked_hosts WHERE id = ?", (host_id,))
        return cursor.rowcount > 0
