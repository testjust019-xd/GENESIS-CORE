"""Permission-aware tool registry and execution foundation for GENESIS CORE.

The initial built-ins are read-only and scoped to the GENESIS workspace.
No shell execution or arbitrary code evaluation is provided.
"""
from __future__ import annotations

import ast
import json
import sqlite3
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


class ToolError(RuntimeError):
    """Base error for tool registration and execution."""


class ToolValidationError(ToolError, ValueError):
    """Raised when tool arguments do not match their JSON schema."""


class ToolPermissionError(ToolError):
    """Raised when a tool is denied by the active permission profile."""


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[[dict[str, Any]], Any]
    capabilities: frozenset[str] = field(default_factory=frozenset)
    risk: str = "read"
    timeout_seconds: int = 10


@dataclass(frozen=True)
class PermissionDecision:
    action: str
    reason: str


@dataclass(frozen=True)
class ToolResult:
    tool: str
    status: str
    output: Any = None
    approval_id: str | None = None
    reason: str | None = None


def validate_arguments(schema: dict[str, Any], arguments: dict[str, Any]) -> None:
    """Validate the intentionally small JSON Schema subset used by core tools."""
    if schema.get("type") != "object":
        raise ToolValidationError("Tool parameter schema must have type 'object'.")
    if not isinstance(arguments, dict):
        raise ToolValidationError("Tool arguments must be a JSON object.")

    properties = schema.get("properties", {})
    required = schema.get("required", [])
    if not isinstance(properties, dict) or not isinstance(required, list):
        raise ToolValidationError("Invalid tool schema definition.")
    missing = [key for key in required if key not in arguments]
    if missing:
        raise ToolValidationError(f"Missing required argument(s): {', '.join(missing)}")
    if schema.get("additionalProperties", False) is False:
        unknown = set(arguments) - set(properties)
        if unknown:
            raise ToolValidationError(f"Unknown argument(s): {', '.join(sorted(unknown))}")

    expected_types = {
        "string": str, "integer": int, "number": (int, float), "boolean": bool,
        "object": dict, "array": list,
    }
    for key, value in arguments.items():
        definition = properties.get(key)
        if definition is None:
            continue
        expected = expected_types.get(definition.get("type"))
        if expected and (not isinstance(value, expected) or (
            definition.get("type") == "integer" and isinstance(value, bool)
        )):
            raise ToolValidationError(f"Argument '{key}' must be {definition['type']}.")
        if isinstance(value, str):
            if len(value) > definition.get("maxLength", 10000):
                raise ToolValidationError(f"Argument '{key}' is too long.")
            if "enum" in definition and value not in definition["enum"]:
                raise ToolValidationError(f"Argument '{key}' must be one of: {definition['enum']}.")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if value < definition.get("minimum", float("-inf")):
                raise ToolValidationError(f"Argument '{key}' is below its minimum.")
            if value > definition.get("maximum", float("inf")):
                raise ToolValidationError(f"Argument '{key}' exceeds its maximum.")


class ToolRegistry:
    """In-memory registry; duplicate names are rejected to avoid silent overrides."""

    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        if not spec.name or not spec.name.replace("_", "").isalnum():
            raise ToolError("Tool names may contain only letters, numbers and underscores.")
        if spec.name in self._tools:
            raise ToolError(f"Tool already registered: {spec.name}")
        if spec.risk not in {"read", "write", "network", "system"}:
            raise ToolError(f"Unsupported risk category: {spec.risk}")
        if spec.timeout_seconds < 1 or spec.timeout_seconds > 300:
            raise ToolError("Tool timeout must be between 1 and 300 seconds.")
        self._tools[spec.name] = spec

    def get(self, name: str) -> ToolSpec:
        try:
            return self._tools[name]
        except KeyError as exc:
            raise ToolError(f"Unknown tool: {name}") from exc

    def list(self) -> list[dict[str, Any]]:
        return [
            {"name": item.name, "description": item.description,
             "capabilities": sorted(item.capabilities), "risk": item.risk,
             "parameters": item.parameters}
            for item in sorted(self._tools.values(), key=lambda tool: tool.name)
        ]


class PermissionManager:
    """Fail-closed permission policy with explicit approval for elevated actions."""

    def __init__(self, profile: dict[str, Any] | None = None) -> None:
        self.profile = profile or {}

    def decide(self, spec: ToolSpec) -> PermissionDecision:
        if self.profile.get("deny_all", False):
            return PermissionDecision("deny", "All tool execution is disabled.")
        denied = set(self.profile.get("deny_capabilities", []))
        if spec.capabilities & denied:
            return PermissionDecision("deny", "A required capability is explicitly denied.")
        allowed = set(self.profile.get("allow_capabilities", ["workspace_read", "clock"]))
        if spec.risk == "read" and spec.capabilities <= allowed:
            return PermissionDecision("allow", "Read-only capability is allowed by profile.")
        auto = set(self.profile.get("auto_allow_capabilities", []))
        if auto and spec.capabilities and spec.capabilities <= auto:
            return PermissionDecision("allow", "Allowed automatically by the chosen autonomy level.")
        approval = set(self.profile.get("approval_capabilities", []))
        if spec.capabilities & approval or spec.risk != "read":
            return PermissionDecision("approval_required", "This action requires user approval.")
        return PermissionDecision("deny", "No permission was granted for this capability.")


class ApprovalStore:
    """Durable approval queue sharing the GENESIS SQLite database."""

    def __init__(self, database_path: str | Path) -> None:
        self.database_path = Path(database_path)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.database_path) as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS tool_approvals (
                    id TEXT PRIMARY KEY, tool_name TEXT NOT NULL, arguments TEXT NOT NULL,
                    status TEXT NOT NULL, reason TEXT NOT NULL,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                )
            """)

    @staticmethod
    def _now() -> str:
        return datetime.now(UTC).isoformat()

    def create(self, tool_name: str, arguments: dict[str, Any], reason: str) -> str:
        approval_id = uuid.uuid4().hex[:12]
        now = self._now()
        with sqlite3.connect(self.database_path) as db:
            db.execute(
                "INSERT INTO tool_approvals VALUES (?, ?, ?, 'pending', ?, ?, ?)",
                (approval_id, tool_name, json.dumps(arguments), reason, now, now),
            )
        return approval_id

    def get(self, approval_id: str) -> dict[str, Any] | None:
        with sqlite3.connect(self.database_path) as db:
            db.row_factory = sqlite3.Row
            row = db.execute("SELECT * FROM tool_approvals WHERE id = ?", (approval_id,)).fetchone()
        return dict(row) if row else None

    def list(self, status: str | None = "pending") -> list[dict[str, Any]]:
        with sqlite3.connect(self.database_path) as db:
            db.row_factory = sqlite3.Row
            if status is None:
                rows = db.execute("SELECT * FROM tool_approvals ORDER BY created_at").fetchall()
            else:
                rows = db.execute(
                    "SELECT * FROM tool_approvals WHERE status = ? ORDER BY created_at",
                    (status,),
                ).fetchall()
        return [dict(row) for row in rows]

    def find_approved(self, tool_name: str, arguments: dict[str, Any]) -> str | None:
        """Find a one-time approval matching this exact tool request."""
        with sqlite3.connect(self.database_path) as db:
            rows = db.execute(
                "SELECT id, arguments FROM tool_approvals WHERE tool_name = ? "
                "AND status = 'approved' ORDER BY created_at",
                (tool_name,),
            ).fetchall()
        for approval_id, encoded in rows:
            if json.loads(encoded) == arguments:
                return approval_id
        return None

    def mark_used(self, approval_id: str) -> None:
        with sqlite3.connect(self.database_path) as db:
            cursor = db.execute(
                "UPDATE tool_approvals SET status = 'used', updated_at = ? "
                "WHERE id = ? AND status = 'approved'",
                (self._now(), approval_id),
            )
            if cursor.rowcount != 1:
                raise ToolError("Approval is no longer available for use.")
    def decide(self, approval_id: str, approved: bool) -> dict[str, Any]:
        current = self.get(approval_id)
        if current is None:
            raise ToolError(f"Approval request not found: {approval_id}")
        if current["status"] != "pending":
            raise ToolError("Approval request has already been decided.")
        status = "approved" if approved else "rejected"
        with sqlite3.connect(self.database_path) as db:
            db.execute(
                "UPDATE tool_approvals SET status = ?, updated_at = ? WHERE id = ?",
                (status, self._now(), approval_id),
            )
        return self.get(approval_id) or current


class ToolExecutor:
    """Validates, authorizes and dispatches registered tools."""

    def __init__(
        self, registry: ToolRegistry, permissions: PermissionManager, approvals: ApprovalStore
    ) -> None:
        self.registry = registry
        self.permissions = permissions
        self.approvals = approvals

    def execute(
        self, name: str, arguments: dict[str, Any], approval_id: str | None = None
    ) -> ToolResult:
        spec = self.registry.get(name)
        validate_arguments(spec.parameters, arguments)
        decision = self.permissions.decide(spec)
        if decision.action == "deny":
            raise ToolPermissionError(decision.reason)
        if decision.action == "approval_required":
            if not approval_id:
                request_id = self.approvals.create(name, arguments, decision.reason)
                return ToolResult(name, "approval_required", approval_id=request_id,
                                  reason=decision.reason)
            request = self.approvals.get(approval_id)
            if not request or request["tool_name"] != name:
                raise ToolPermissionError("Approval does not match this tool.")
            if json.loads(request["arguments"]) != arguments:
                raise ToolPermissionError("Approval arguments do not match this request.")
            if request["status"] != "approved":
                raise ToolPermissionError(f"Approval is {request['status']}.")
        try:
            output = spec.handler(arguments)
        except ToolError:
            raise
        except Exception as exc:
            raise ToolError(f"Tool '{name}' failed: {exc}") from exc
        if decision.action == "approval_required" and approval_id:
            self.approvals.mark_used(approval_id)
        return ToolResult(name, "completed", output=output)


def build_core_registry(workspace: str | Path, research_engine: Any | None = None) -> ToolRegistry:
    """Create safe built-ins; filesystem access is confined to workspace."""
    root = Path(workspace).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    registry = ToolRegistry()

    registry.register(ToolSpec(
        name="time_now", description="Return the current UTC time.",
        parameters={"type": "object", "properties": {}, "additionalProperties": False},
        handler=lambda _: {"utc": datetime.now(UTC).isoformat()},
        capabilities=frozenset({"clock"}),
    ))

    registry.register(ToolSpec(
        name="workspace_list", description="List entries in a workspace directory.",
        parameters={"type": "object", "properties": {
            "path": {"type": "string", "maxLength": 500}},
            "additionalProperties": False},
        handler=lambda args: _list_workspace(root, args.get("path", ".")),
        capabilities=frozenset({"workspace_read"}),
    ))

    registry.register(ToolSpec(
        name="read_text_file", description="Read a UTF-8 text file inside the workspace (max 256 KB).",
        parameters={"type": "object", "properties": {
            "path": {"type": "string", "maxLength": 500}},
            "required": ["path"], "additionalProperties": False},
        handler=lambda args: _read_workspace_file(root, args["path"]),
        capabilities=frozenset({"workspace_read"}),
    ))
    if research_engine is not None:
        registry.register(ToolSpec(
            name="research_search",
            description="Search configured web providers or local GENESIS knowledge; every research search requires user approval.",
            parameters={"type": "object", "properties": {
                "query": {"type": "string", "maxLength": 500},
                "limit": {"type": "integer", "minimum": 1, "maximum": 10}},
                "required": ["query"], "additionalProperties": False},
            handler=lambda args: _run_research_search(research_engine, args),
            capabilities=frozenset({"research_network"}), risk="network", timeout_seconds=30,
        ))
        registry.register(ToolSpec(
            name="research_sources",
            description="List locally stored research sources, optionally filtered by review status.",
            parameters={"type": "object", "properties": {
                "review_status": {"type": "string", "enum": ["pending", "approved", "rejected"]},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50}},
                "additionalProperties": False},
            handler=lambda args: research_engine.list_sources(
                review_status=args.get("review_status")
            )[:args.get("limit", 20)],
            capabilities=frozenset({"workspace_read"}),
        ))
    
    _register_workspace_write_tools(registry, root)
    return registry


def _run_research_search(engine: Any, arguments: dict[str, Any]) -> dict[str, Any]:
    result = engine.search(arguments["query"], arguments.get("limit", 8))
    return {
        "run_id": result["id"], "mode": result["mode"], "provider": result["provider"],
        "source_count": result["source_count"], "notice": result["notice"],
        "sources": [{
            "id": source["id"], "title": source["title"], "url": source["url"],
            "snippet": source["snippet"], "review_status": source["review_status"],
        } for source in result["sources"]],
    }


def _safe_path(root: Path, relative: str) -> Path:
    candidate = (root / relative).resolve()
    if candidate != root and root not in candidate.parents:
        raise ToolPermissionError("Path escapes the GENESIS workspace.")
    return candidate


def _list_workspace(root: Path, relative: str) -> list[dict[str, str]]:
    directory = _safe_path(root, relative)
    if not directory.is_dir():
        raise ToolError("Workspace directory not found.")
    return [{"name": item.name, "type": "directory" if item.is_dir() else "file"}
            for item in sorted(directory.iterdir(), key=lambda entry: entry.name.lower())]


def _read_workspace_file(root: Path, relative: str) -> dict[str, str]:
    path = _safe_path(root, relative)
    if not path.is_file():
        raise ToolError("Workspace file not found.")
    if path.stat().st_size > 256 * 1024:
        raise ToolError("File exceeds the 256 KB read limit.")
    try:
        return {"path": relative, "content": path.read_text(encoding="utf-8")}
    except UnicodeDecodeError as exc:
        raise ToolError("File is not valid UTF-8 text.") from exc


def _verify_python_file(root: Path, relative: str) -> dict[str, Any]:
    """Parse a workspace Python file without executing it."""
    path = _safe_path(root, relative)
    if path == root:
        raise ToolError("Python verification target must be a file inside the workspace.")
    if path.suffix.lower() != ".py":
        raise ToolError("Python verification only accepts .py files.")
    if not path.is_file():
        raise ToolError("Python verification target must be an existing workspace file.")
    if path.stat().st_size > 256 * 1024:
        raise ToolError("Python file exceeds the 256 KB verification limit.")
    try:
        source = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise ToolError("Python file is not valid UTF-8 text.") from exc
    try:
        tree = ast.parse(source, filename=relative)
    except SyntaxError as exc:
        return {
            "path": relative, "valid": False, "check": "python_ast",
            "error": exc.msg, "line": exc.lineno, "column": exc.offset,
            "notice": "Syntax only; the file was not executed.",
        }
    return {
        "path": relative, "valid": True, "check": "python_ast",
        "top_level_definitions": [
            node.name for node in tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        ],
        "import_count": sum(isinstance(node, (ast.Import, ast.ImportFrom)) for node in ast.walk(tree)),
        "notice": "Python syntax is valid. Runtime behavior and logic were not tested; the file was not executed.",
    }


def _write_workspace_file(root: Path, relative: str, content: str) -> dict[str, Any]:
    """Create or replace a UTF-8 text file inside the workspace."""
    path = _safe_path(root, relative)
    if path == root:
        raise ToolError("A file path is required.")
    if not path.parent.is_dir():
        raise ToolError("Parent directory does not exist; create it first.")
    encoded = content.encode("utf-8")
    if len(encoded) > 256 * 1024:
        raise ToolError("File content exceeds the 256 KB write limit.")
    if path.exists() and not path.is_file():
        raise ToolError("Target path exists and is not a regular file.")
    created = not path.exists()
    path.write_text(content, encoding="utf-8")
    result = {"path": relative, "bytes_written": len(encoded), "created": created}
    if path.suffix.lower() == ".py":
        result["verification"] = _verify_python_file(root, relative)
    return result


def _create_workspace_directory(root: Path, relative: str) -> dict[str, str]:
    """Create one directory inside the workspace; parent must already exist."""
    path = _safe_path(root, relative)
    if path == root:
        raise ToolError("Choose a directory name inside the workspace.")
    if not path.parent.is_dir():
        raise ToolError("Parent directory does not exist.")
    path.mkdir(exist_ok=True)
    if not path.is_dir():
        raise ToolError("Target path exists and is not a directory.")
    return {"path": relative, "status": "created"}


def _apply_workspace_patch(root: Path, relative: str, old_text: str, new_text: str) -> dict[str, Any]:
    """Replace one exact, unique text fragment in a workspace file."""
    path = _safe_path(root, relative)
    if path == root or not path.is_file():
        raise ToolError("Patch target must be an existing workspace file.")
    if path.stat().st_size > 256 * 1024:
        raise ToolError("Patch target exceeds the 256 KB limit.")
    try:
        original = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise ToolError("Patch target is not valid UTF-8 text.") from exc
    if not old_text:
        raise ToolError("Patch search text cannot be empty.")
    matches = original.count(old_text)
    if matches != 1:
        raise ToolError(f"Patch must match exactly once; found {matches} matches.")
    updated = original.replace(old_text, new_text, 1)
    if updated == original:
        raise ToolError("Patch does not change the file.")
    if len(updated.encode("utf-8")) > 256 * 1024:
        raise ToolError("Patched file exceeds the 256 KB limit.")
    path.write_text(updated, encoding="utf-8")
    result = {"path": relative, "bytes_written": len(updated.encode("utf-8")),
              "replaced_characters": len(old_text), "status": "patched"}
    if path.suffix.lower() == ".py":
        result["verification"] = _verify_python_file(root, relative)
    return result


def _register_workspace_write_tools(registry: ToolRegistry, root: Path) -> None:
    registry.register(ToolSpec(
        name="verify_python_file",
        description="Check Python syntax in an existing workspace .py file without executing it.",
        parameters={"type": "object", "properties": {
            "path": {"type": "string", "maxLength": 500}},
            "required": ["path"], "additionalProperties": False},
        handler=lambda args: _verify_python_file(root, args["path"]),
        capabilities=frozenset({"workspace_read"}),
    ))
    registry.register(ToolSpec(
        name="apply_text_patch",
        description="Replace one exact, unique text fragment in an existing workspace file; requires user approval.",
        parameters={"type": "object", "properties": {
            "path": {"type": "string", "maxLength": 500},
            "old_text": {"type": "string", "maxLength": 262144},
            "new_text": {"type": "string", "maxLength": 262144}},
            "required": ["path", "old_text", "new_text"], "additionalProperties": False},
        handler=lambda args: _apply_workspace_patch(
            root, args["path"], args["old_text"], args["new_text"]
        ),
        capabilities=frozenset({"workspace_write"}), risk="write",
    ))
    registry.register(ToolSpec(
        name="write_text_file",
        description="Create or replace a UTF-8 text file inside the GENESIS workspace (max 256 KB); requires user approval.",
        parameters={"type": "object", "properties": {
            "path": {"type": "string", "maxLength": 500},
            "content": {"type": "string", "maxLength": 262144}},
            "required": ["path", "content"], "additionalProperties": False},
        handler=lambda args: _write_workspace_file(root, args["path"], args["content"]),
        capabilities=frozenset({"workspace_write"}), risk="write",
    ))
    registry.register(ToolSpec(
        name="create_directory",
        description="Create a directory inside the GENESIS workspace; requires user approval.",
        parameters={"type": "object", "properties": {
            "path": {"type": "string", "maxLength": 500}},
            "required": ["path"], "additionalProperties": False},
        handler=lambda args: _create_workspace_directory(root, args["path"]),
        capabilities=frozenset({"workspace_write"}), risk="write",
    ))


__all__ = [
    "ApprovalStore", "PermissionDecision", "PermissionManager", "ToolError",
    "ToolExecutor", "ToolPermissionError", "ToolRegistry", "ToolResult",
    "ToolSpec", "ToolValidationError", "build_core_registry", "validate_arguments",
]
