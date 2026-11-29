"""Read-only view of GENESIS's workspace for Studio: tree, file text and write diffs.

Everything is confined to the workspace root; symlinks that leave it are ignored.
"""

from __future__ import annotations

import difflib
from pathlib import Path
from typing import Any

MAX_FILE_BYTES = 256 * 1024
MAX_ENTRIES = 500


class WorkspaceError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status, self.message = status, message


def resolve(root: Path, relative: str) -> Path:
    root = root.resolve()
    if "\x00" in relative:
        raise WorkspaceError(422, "Invalid path.")
    target = (root / relative.lstrip("/")).resolve()
    if target != root and root not in target.parents:
        raise WorkspaceError(403, "Path is outside the workspace.")
    return target


def rel(root: Path, target: Path) -> str:
    value = target.resolve().relative_to(root.resolve()).as_posix()
    return "" if value == "." else value


def tree(root: Path, relative: str = "") -> dict[str, Any]:
    root.mkdir(parents=True, exist_ok=True)
    base = resolve(root, relative)
    if not base.is_dir():
        raise WorkspaceError(404, "Folder not found.")
    entries = []
    try:
        items = sorted(base.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
    except OSError as exc:
        raise WorkspaceError(500, f"Cannot read folder: {exc}") from exc
    for item in items[:MAX_ENTRIES]:
        try:
            real = item.resolve()
            real.relative_to(root.resolve())
            is_dir = item.is_dir()
            size = 0 if is_dir else item.stat().st_size
        except (OSError, ValueError):
            continue
        entries.append({"name": item.name, "path": rel(root, real), "type": "dir" if is_dir else "file", "size": size})
    return {"path": rel(root, base), "entries": entries, "truncated": len(items) > MAX_ENTRIES}


def read_file(root: Path, relative: str) -> dict[str, Any]:
    target = resolve(root, relative)
    if not target.is_file():
        raise WorkspaceError(404, "File not found.")
    size = target.stat().st_size
    if size > MAX_FILE_BYTES:
        raise WorkspaceError(413, f"{target.name} is larger than {MAX_FILE_BYTES // 1024} KB.")
    try:
        content = target.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise WorkspaceError(415, f"{target.name} is not a text file.") from exc
    return {"path": rel(root, target), "name": target.name, "size": size, "content": content}


def diff(root: Path, relative: str, content: str) -> dict[str, Any]:
    target = resolve(root, relative)
    is_new = not target.is_file()
    try:
        old = "" if is_new else target.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise WorkspaceError(415, "The current file cannot be compared as text.") from exc
    lines = []
    for line in difflib.unified_diff(old.splitlines(), content.splitlines(), lineterm="", n=2):
        if line.startswith(("---", "+++")):
            continue
        kind = "add" if line.startswith("+") else "del" if line.startswith("-") else "hunk" if line.startswith("@@") else "ctx"
        lines.append({"kind": kind, "text": line})
    return {"path": relative.lstrip("/"), "is_new": is_new, "lines": lines[:2000], "unchanged": not lines}
