"""Normalize model-generated actions into the GENESIS tool protocol."""

from __future__ import annotations

import json
from typing import Any


def _decode_action(content: str, tool_names: set[str] | None = None) -> dict[str, Any] | None:
    """Decode common local-model action formats into GENESIS' canonical protocol."""
    if not isinstance(content, str):
        return None
    raw = content.strip()
    if not raw:
        return None

    candidates = [raw]
    if raw.startswith("```"):
        candidates.append(raw.strip("`").strip())
        lines = raw.splitlines()
        if len(lines) >= 3 and lines[0].lstrip().startswith("```") and lines[-1].strip() == "```":
            candidates.append("\n".join(lines[1:-1]).strip())

    value = None
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except (TypeError, json.JSONDecodeError):
            parsed = None
        if isinstance(parsed, dict):
            value = parsed
            break
    if value is None:
        start, end = raw.find("{"), raw.rfind("}")
        if start >= 0 and end > start:
            try:
                parsed = json.loads(raw[start:end + 1])
            except json.JSONDecodeError:
                parsed = None
            if isinstance(parsed, dict):
                value = parsed
    if not isinstance(value, dict):
        return None

    action = str(value.get("action", "")).strip().lower()
    direct_aliases = {
        "create_file": "write_text_file", "write_file": "write_text_file",
        "save_file": "write_text_file", "create_text_file": "write_text_file",
        "patch_file": "apply_text_patch",
    }
    if action in {"final", "answer", "respond"}:
        message = value.get("message", value.get("response", value.get("content", "")))
        return {"action": "final", "message": str(message)}
    if action in direct_aliases:
        arguments = value.get("arguments", value.get("parameters", value.get("input")))
        if not isinstance(arguments, dict):
            arguments = {
                key: value[key] for key in ("path", "content", "old_text", "new_text")
                if key in value
            }
        return {"action": "tool", "tool": direct_aliases[action], "arguments": arguments}

    if not action and "tool" not in value and "tool_name" not in value and "function" not in value:
        for key in ("message", "response", "answer", "content", "text", "reply"):
            if isinstance(value.get(key), str):
                return {"action": "final", "message": value[key]}

    tool_call_actions = {"tool", "tool_call", "call_tool", "execute_tool", "function_call"}
    tool = value.get("tool", value.get("tool_name", value.get("name")))
    function = value.get("function")
    if isinstance(function, dict):
        tool = tool or function.get("name")
    if action in tool_call_actions or (not action and isinstance(tool, str)):
        arguments = value.get(
            "arguments", value.get("parameters", value.get("input", value.get("args")))
        )
        if arguments is None and isinstance(function, dict):
            arguments = function.get("arguments", {})
        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments)
            except json.JSONDecodeError:
                return {"action": "tool", "tool": tool, "arguments": {}}
        if not isinstance(arguments, dict):
            arguments = {}
        aliases = {
            "create_file": "write_text_file", "write_file": "write_text_file",
            "save_file": "write_text_file", "read_file": "read_text_file",
            "list_files": "workspace_list", "list_directory": "workspace_list",
        }
        tool = aliases.get(str(tool), tool)
        if isinstance(tool, str):
            return {"action": "tool", "tool": tool, "arguments": arguments}
    return value


def _partial_final_message(raw: str) -> str:
    """Decode the available prefix of a streamed final-action JSON message."""
    import re

    if not re.search(r'"action"\s*:\s*"final"', raw):
        return ""
    match = re.search(r'"message"\s*:\s*"', raw)
    if not match:
        return ""
    encoded = []
    escaped = False
    for char in raw[match.end():]:
        if escaped:
            encoded.append(char)
            escaped = False
        elif char == "\\":
            encoded.append(char)
            escaped = True
        elif char == '"':
            break
        else:
            encoded.append(char)
    if escaped and encoded:
        encoded.pop()
    try:
        return json.loads('"' + "".join(encoded) + '"')
    except json.JSONDecodeError:
        return ""
