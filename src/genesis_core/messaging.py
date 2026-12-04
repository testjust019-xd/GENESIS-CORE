"""Unified messaging bridge foundation for Telegram, WhatsApp, Discord, Matrix, Slack, Signal, SMS, and Email."""

from __future__ import annotations

import json
import os
import sqlite3
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from genesis_core.config import read_settings
from genesis_core.state import StateStore

PLATFORM_LIMITS: dict[str, int] = {
    "telegram": 4096,
    "whatsapp": 4096,
    "discord": 2000,
    "slack": 4000,
    "matrix": 8000,
    "signal": 4000,
    "sms": 1600,
    "email": 32000,
}
DEFAULT_MAX_LENGTH = 4000


class MessagingError(RuntimeError):
    """Raised when a messaging bridge operation fails."""


@dataclass(frozen=True)
class IncomingMessage:
    """Normalized inbound message from any messaging platform."""

    platform: str
    chat_id: str
    user_id: str
    text: str
    username: str = ""
    message_id: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class OutgoingMessage:
    """Normalized outbound reply split into platform-safe chunks."""

    platform: str
    chat_id: str
    session_id: str
    text: str
    chunks: tuple[str, ...]
    reply_to: str | None = None
    blocked: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "platform": self.platform,
            "chat_id": self.chat_id,
            "session_id": self.session_id,
            "text": self.text,
            "chunks": list(self.chunks),
            "reply_to": self.reply_to,
            "blocked": self.blocked,
        }


def split_message(text: str, max_length: int = DEFAULT_MAX_LENGTH) -> tuple[str, ...]:
    """Split ``text`` into chunks <= ``max_length`` preferring paragraph/line/word boundaries."""
    cleaned = text.strip()
    if not cleaned:
        return ("",)
    limit = max(64, int(max_length))
    if len(cleaned) <= limit:
        return (cleaned,)

    chunks: list[str] = []
    remaining = cleaned
    while len(remaining) > limit:
        window = remaining[:limit]
        cut = -1
        for sep in ("\n\n", "\n", " "):
            idx = window.rfind(sep)
            if idx > limit // 3:
                cut = idx
                break
        if cut <= 0:
            cut = limit
        chunks.append(remaining[:cut].rstrip())
        remaining = remaining[cut:].lstrip()
    if remaining:
        chunks.append(remaining)
    return tuple(chunks)


def _default_http_json(
    url: str,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 20.0,
) -> tuple[int, dict[str, Any]]:
    req_headers = {"Accept": "application/json", "User-Agent": "genesis-messaging"}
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
        raise MessagingError(f"Messaging HTTP request failed: {exc}") from exc


class MessagingBridge:
    """Shared SQLite-backed router connecting any messaging platform to GENESIS sessions."""

    def __init__(
        self,
        store: StateStore | None = None,
        reply_fn: Callable[[str, str], str] | None = None,
    ) -> None:
        self.store = store or StateStore()
        self.database_path = self.store.database_path
        self._reply_fn = reply_fn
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
                CREATE TABLE IF NOT EXISTS messaging_channels (
                    platform TEXT PRIMARY KEY,
                    enabled INTEGER NOT NULL DEFAULT 0,
                    allow_all INTEGER NOT NULL DEFAULT 0,
                    allowed_users_json TEXT NOT NULL DEFAULT '[]',
                    config_json TEXT NOT NULL DEFAULT '{}',
                    updated_at TEXT NOT NULL
                )
                """
            )
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS messaging_threads (
                    platform TEXT NOT NULL,
                    external_chat_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    last_user_id TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (platform, external_chat_id)
                )
                """
            )
            db.execute(
                """
                CREATE TABLE IF NOT EXISTS messaging_audit (
                    id TEXT PRIMARY KEY,
                    platform TEXT NOT NULL,
                    chat_id TEXT NOT NULL,
                    user_id TEXT NOT NULL,
                    direction TEXT NOT NULL,
                    status TEXT NOT NULL,
                    detail TEXT,
                    created_at TEXT NOT NULL
                )
                """
            )

    @staticmethod
    def _now() -> str:
        return datetime.now(UTC).isoformat()

    @staticmethod
    def _norm_platform(platform: str) -> str:
        cleaned = platform.strip().lower()
        if not cleaned or not cleaned.replace("_", "").replace("-", "").isalnum():
            raise MessagingError(f"Invalid platform name: {platform!r}")
        return cleaned

    def configure_channel(
        self,
        platform: str,
        enabled: bool | None = None,
        allowed_users: list[str] | None = None,
        allow_all: bool | None = None,
        config: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        plat = self._norm_platform(platform)
        current = self.get_channel(plat)
        now = self._now()
        new_enabled = int(current["enabled"] if enabled is None else bool(enabled))
        new_allow_all = int(current["allow_all"] if allow_all is None else bool(allow_all))
        new_users = current["allowed_users"] if allowed_users is None else sorted({str(u).strip() for u in allowed_users if str(u).strip()})
        new_cfg = dict(current["config"])
        if config:
            new_cfg.update(config)

        with self._connect() as db:
            db.execute(
                """
                INSERT INTO messaging_channels(platform, enabled, allow_all, allowed_users_json, config_json, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(platform) DO UPDATE SET
                    enabled = excluded.enabled,
                    allow_all = excluded.allow_all,
                    allowed_users_json = excluded.allowed_users_json,
                    config_json = excluded.config_json,
                    updated_at = excluded.updated_at
                """,
                (plat, new_enabled, new_allow_all, json.dumps(new_users), json.dumps(new_cfg), now),
            )
        return self.get_channel(plat)

    def get_channel(self, platform: str) -> dict[str, Any]:
        plat = self._norm_platform(platform)
        with self._connect() as db:
            row = db.execute("SELECT * FROM messaging_channels WHERE platform = ?", (plat,)).fetchone()
        if row is None:
            return {
                "platform": plat,
                "enabled": False,
                "allow_all": False,
                "allowed_users": [],
                "config": {},
                "updated_at": None,
            }
        return {
            "platform": row["platform"],
            "enabled": bool(row["enabled"]),
            "allow_all": bool(row["allow_all"]),
            "allowed_users": json.loads(row["allowed_users_json"] or "[]"),
            "config": json.loads(row["config_json"] or "{}"),
            "updated_at": row["updated_at"],
        }

    def list_channels(self) -> list[dict[str, Any]]:
        with self._connect() as db:
            rows = db.execute("SELECT platform FROM messaging_channels ORDER BY platform ASC").fetchall()
        return [self.get_channel(row["platform"]) for row in rows]

    def allow_user(self, platform: str, user_id: str, enable_channel: bool = True) -> dict[str, Any]:
        channel = self.get_channel(platform)
        users = list(channel["allowed_users"])
        uid = str(user_id).strip()
        if uid and uid not in users:
            users.append(uid)
        return self.configure_channel(
            platform,
            enabled=True if enable_channel else None,
            allowed_users=users,
        )

    def disallow_user(self, platform: str, user_id: str) -> dict[str, Any]:
        channel = self.get_channel(platform)
        uid = str(user_id).strip()
        users = [u for u in channel["allowed_users"] if u != uid]
        return self.configure_channel(platform, allowed_users=users)

    def is_authorized(self, platform: str, user_id: str) -> tuple[bool, str]:
        channel = self.get_channel(platform)
        if not channel["enabled"]:
            return False, f"Channel '{channel['platform']}' is disabled."
        if channel["allow_all"]:
            return True, "allow_all"
        if str(user_id).strip() in set(channel["allowed_users"]):
            return True, "allowlist"
        return False, f"User '{user_id}' is not in the allowlist for '{channel['platform']}'."

    def list_threads(self, platform: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as db:
            if platform:
                rows = db.execute(
                    "SELECT * FROM messaging_threads WHERE platform = ? ORDER BY updated_at DESC",
                    (self._norm_platform(platform),),
                ).fetchall()
            else:
                rows = db.execute("SELECT * FROM messaging_threads ORDER BY updated_at DESC").fetchall()
        return [dict(row) for row in rows]

    def get_or_create_session(self, platform: str, chat_id: str, title: str = "") -> str:
        plat = self._norm_platform(platform)
        cid = str(chat_id).strip()
        with self._connect() as db:
            row = db.execute(
                "SELECT session_id FROM messaging_threads WHERE platform = ? AND external_chat_id = ?",
                (plat, cid),
            ).fetchone()
            if row is not None and self.store.get_session(row["session_id"]) is not None:
                return str(row["session_id"])

        session_title = title.strip() or f"{plat.capitalize()} · {cid}"
        session = self.store.create_session(title=session_title)
        now = self._now()
        with self._connect() as db:
            db.execute(
                """
                INSERT INTO messaging_threads(platform, external_chat_id, session_id, title, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(platform, external_chat_id) DO UPDATE SET
                    session_id = excluded.session_id,
                    title = excluded.title,
                    updated_at = excluded.updated_at
                """,
                (plat, cid, session["id"], session["title"], now, now),
            )
        return str(session["id"])

    def reset_session(self, platform: str, chat_id: str, title: str = "") -> str:
        plat = self._norm_platform(platform)
        cid = str(chat_id).strip()
        session_title = title.strip() or f"{plat.capitalize()} · {cid}"
        session = self.store.create_session(title=session_title)
        now = self._now()
        with self._connect() as db:
            db.execute(
                """
                INSERT INTO messaging_threads(platform, external_chat_id, session_id, title, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(platform, external_chat_id) DO UPDATE SET
                    session_id = excluded.session_id,
                    title = excluded.title,
                    updated_at = excluded.updated_at
                """,
                (plat, cid, session["id"], session["title"], now, now),
            )
        return str(session["id"])

    def _audit(self, platform: str, chat_id: str, user_id: str, direction: str, status: str, detail: str = "") -> None:
        with self._connect() as db:
            db.execute(
                """
                INSERT INTO messaging_audit(id, platform, chat_id, user_id, direction, status, detail, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (uuid.uuid4().hex[:12], platform, chat_id, user_id, direction, status, detail[:500], self._now()),
            )

    def _default_reply(self, session_id: str, text: str) -> str:
        from genesis_core.agent import AgentRuntime, build_default_tool_executor

        tool_executor, _ = build_default_tool_executor(self.store)
        runtime = AgentRuntime(store=self.store, tool_executor=tool_executor)
        result = runtime.chat(session_id, text)
        return str(result.get("assistant_message", {}).get("content") or result.get("reply") or "")

    def handle_incoming(self, message: IncomingMessage) -> OutgoingMessage:
        """Process an incoming message, enforcing auth, commands, and session persistence."""
        plat = self._norm_platform(message.platform)
        max_len = PLATFORM_LIMITS.get(plat, DEFAULT_MAX_LENGTH)
        allowed, reason = self.is_authorized(plat, message.user_id)
        if not allowed:
            self._audit(plat, message.chat_id, message.user_id, "inbound", "blocked", reason)
            deny_text = f"Unauthorized: {reason}"
            return OutgoingMessage(
                platform=plat,
                chat_id=message.chat_id,
                session_id="",
                text=deny_text,
                chunks=split_message(deny_text, max_len),
                reply_to=message.message_id,
                blocked=True,
            )

        text = message.text.strip()
        if not text:
            raise MessagingError("Incoming message text is empty.")

        label = f"{plat.capitalize()} · {message.username or message.user_id}"
        if text.startswith("/new"):
            custom_title = text[4:].strip()
            session_id = self.reset_session(plat, message.chat_id, title=custom_title or label)
            reply_text = f"Started a new GENESIS conversation ({session_id})."
            self._audit(plat, message.chat_id, message.user_id, "inbound", "command_new", session_id)
            return OutgoingMessage(plat, message.chat_id, session_id, reply_text, split_message(reply_text, max_len), message.message_id)

        session_id = self.get_or_create_session(plat, message.chat_id, title=label)
        if text == "/help":
            reply_text = "Commands: /new [title] — start a new session · /status — show session and model info · /help — show this help"
            return OutgoingMessage(plat, message.chat_id, session_id, reply_text, split_message(reply_text, max_len), message.message_id)

        if text == "/status":
            model_cfg = read_settings().get("model") or {}
            model_label = f"{model_cfg.get('provider')}/{model_cfg.get('name')}" if model_cfg.get("name") else "auto-detected"
            msg_count = len(self.store.list_messages(session_id))
            reply_text = f"GENESIS Bridge ({plat}) · Session: {session_id} · Messages: {msg_count} · Model: {model_label}"
            return OutgoingMessage(plat, message.chat_id, session_id, reply_text, split_message(reply_text, max_len), message.message_id)

        with self._connect() as db:
            db.execute(
                "UPDATE messaging_threads SET last_user_id = ?, updated_at = ? WHERE platform = ? AND external_chat_id = ?",
                (message.user_id, self._now(), plat, message.chat_id),
            )

        self._audit(plat, message.chat_id, message.user_id, "inbound", "accepted", f"len={len(text)}")
        if self._reply_fn is not None:
            self.store.add_message(session_id, "user", text)
            reply_text = self._reply_fn(session_id, text)
            self.store.add_message(session_id, "assistant", reply_text)
        else:
            reply_text = self._default_reply(session_id, text)

        self._audit(plat, message.chat_id, message.user_id, "outbound", "sent", f"len={len(reply_text)}")
        return OutgoingMessage(
            platform=plat,
            chat_id=message.chat_id,
            session_id=session_id,
            text=reply_text,
            chunks=split_message(reply_text, max_len),
            reply_to=message.message_id,
        )


# ---- Ready-to-use platform adapters
class TelegramAdapter:
    """Telegram Bot API adapter (supports both long-polling and webhooks)."""

    platform = "telegram"

    def __init__(
        self,
        token: str | None = None,
        http_client: Callable[..., tuple[int, dict[str, Any]]] | None = None,
    ) -> None:
        self.token = (token or os.environ.get("GENESIS_TELEGRAM_TOKEN") or "").strip()
        self._http = http_client or _default_http_json

    def _api_url(self, method: str) -> str:
        if not self.token:
            raise MessagingError("Telegram bot token is not configured (set GENESIS_TELEGRAM_TOKEN).")
        return f"https://api.telegram.org/bot{self.token}/{method}"

    @staticmethod
    def parse_update(update: dict[str, Any]) -> IncomingMessage | None:
        msg = update.get("message") or update.get("edited_message")
        if not isinstance(msg, dict):
            return None
        text = str(msg.get("text") or "").strip()
        if not text:
            return None
        chat = msg.get("chat") or {}
        sender = msg.get("from") or {}
        return IncomingMessage(
            platform="telegram",
            chat_id=str(chat.get("id") or ""),
            user_id=str(sender.get("id") or ""),
            username=str(sender.get("username") or sender.get("first_name") or ""),
            text=text,
            message_id=str(msg.get("message_id")) if msg.get("message_id") is not None else None,
            metadata={"update_id": update.get("update_id")},
        )

    def send(self, outgoing: OutgoingMessage) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        for chunk in outgoing.chunks:
            if not chunk:
                continue
            status, body = self._http(
                self._api_url("sendMessage"),
                method="POST",
                payload={"chat_id": outgoing.chat_id, "text": chunk},
            )
            if status >= 400 or not body.get("ok", True):
                raise MessagingError(f"Telegram sendMessage failed (HTTP {status}): {body}")
            results.append(body)
        return results

    def poll_once(self, bridge: MessagingBridge, offset: int = 0, timeout: int = 20) -> int:
        status, body = self._http(
            self._api_url("getUpdates"),
            method="POST",
            payload={"offset": offset, "timeout": timeout, "allowed_updates": ["message"]},
            timeout=float(timeout) + 10.0,
        )
        if status >= 400 or not body.get("ok"):
            raise MessagingError(f"Telegram getUpdates failed (HTTP {status}): {body}")
        next_offset = offset
        for update in body.get("result") or []:
            uid = int(update.get("update_id", 0))
            next_offset = max(next_offset, uid + 1)
            incoming = self.parse_update(update)
            if incoming is None:
                continue
            outgoing = bridge.handle_incoming(incoming)
            if not outgoing.blocked:
                self.send(outgoing)
        return next_offset

    def run_polling(self, bridge: MessagingBridge, stop_event: Any = None) -> None:
        offset = 0
        while stop_event is None or not stop_event.is_set():
            try:
                offset = self.poll_once(bridge, offset=offset)
            except MessagingError:
                time.sleep(2.0)


class WhatsAppCloudAdapter:
    """Meta WhatsApp Cloud API adapter (webhook verification + inbound parsing + Graph API send)."""

    platform = "whatsapp"

    def __init__(
        self,
        access_token: str | None = None,
        phone_number_id: str | None = None,
        verify_token: str | None = None,
        http_client: Callable[..., tuple[int, dict[str, Any]]] | None = None,
    ) -> None:
        self.access_token = (access_token or os.environ.get("GENESIS_WHATSAPP_TOKEN") or "").strip()
        self.phone_number_id = (phone_number_id or os.environ.get("GENESIS_WHATSAPP_PHONE_ID") or "").strip()
        self.verify_token = (verify_token or os.environ.get("GENESIS_WHATSAPP_VERIFY_TOKEN") or "").strip()
        self._http = http_client or _default_http_json

    def verify_challenge(self, mode: str | None, token: str | None, challenge: str | None) -> str:
        if mode == "subscribe" and self.verify_token and token == self.verify_token and challenge:
            return challenge
        raise MessagingError("WhatsApp webhook verification failed.")

    @staticmethod
    def parse_webhook(payload: dict[str, Any]) -> list[IncomingMessage]:
        items: list[IncomingMessage] = []
        for entry in payload.get("entry") or []:
            for change in entry.get("changes") or []:
                value = change.get("value") or {}
                contacts = {
                    str(c.get("wa_id") or ""): str((c.get("profile") or {}).get("name") or "")
                    for c in (value.get("contacts") or [])
                }
                for msg in value.get("messages") or []:
                    if msg.get("type") != "text":
                        continue
                    sender = str(msg.get("from") or "").strip()
                    text = str((msg.get("text") or {}).get("body") or "").strip()
                    if not sender or not text:
                        continue
                    items.append(
                        IncomingMessage(
                            platform="whatsapp",
                            chat_id=sender,
                            user_id=sender,
                            username=contacts.get(sender, ""),
                            text=text,
                            message_id=str(msg.get("id")) if msg.get("id") else None,
                        )
                    )
        return items

    def send(self, outgoing: OutgoingMessage) -> list[dict[str, Any]]:
        if not self.access_token or not self.phone_number_id:
            raise MessagingError("WhatsApp Cloud API credentials are not configured.")
        url = f"https://graph.facebook.com/v20.0/{self.phone_number_id}/messages"
        results: list[dict[str, Any]] = []
        for chunk in outgoing.chunks:
            if not chunk:
                continue
            status, body = self._http(
                url,
                method="POST",
                payload={
                    "messaging_product": "whatsapp",
                    "to": outgoing.chat_id,
                    "type": "text",
                    "text": {"body": chunk},
                },
                headers={"Authorization": f"Bearer {self.access_token}"},
            )
            if status >= 400:
                raise MessagingError(f"WhatsApp Cloud API send failed (HTTP {status}): {body}")
            results.append(body)
        return results
