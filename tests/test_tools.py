import pytest

from genesis_core.tools import (
    ApprovalStore,
    PermissionManager,
    ToolError,
    ToolExecutor,
    ToolPermissionError,
    ToolRegistry,
    ToolSpec,
    ToolValidationError,
    build_core_registry,
    validate_arguments,
)


def test_registry_rejects_duplicate_and_unknown_tools():
    registry = ToolRegistry()
    spec = ToolSpec("sample", "Sample", {"type": "object", "properties": {}}, lambda _: {})
    registry.register(spec)
    with pytest.raises(ToolError):
        registry.register(spec)
    with pytest.raises(ToolError):
        registry.get("missing")


def test_schema_validation_checks_required_types_and_unknown_keys():
    schema = {"type": "object", "properties": {"name": {"type": "string"}},
              "required": ["name"], "additionalProperties": False}
    validate_arguments(schema, {"name": "GENESIS"})
    with pytest.raises(ToolValidationError):
        validate_arguments(schema, {})
    with pytest.raises(ToolValidationError):
        validate_arguments(schema, {"name": 42})
    with pytest.raises(ToolValidationError):
        validate_arguments(schema, {"name": "x", "extra": True})


def test_read_only_workspace_tools_are_scoped(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "notes.txt").write_text("hello", encoding="utf-8")
    registry = build_core_registry(workspace)
    executor = ToolExecutor(registry, PermissionManager(), ApprovalStore(tmp_path / "state.db"))

    result = executor.execute("read_text_file", {"path": "notes.txt"})
    assert result.status == "completed"
    assert result.output["content"] == "hello"
    assert executor.execute("workspace_list", {}).output[0]["name"] == "notes.txt"

    with pytest.raises(ToolPermissionError):
        executor.execute("read_text_file", {"path": "../outside.txt"})


def test_approval_required_actions_are_persisted_and_gated(tmp_path):
    registry = ToolRegistry()
    registry.register(ToolSpec(
        "write_note", "Write a note", {"type": "object", "properties": {}},
        lambda _: {"written": True}, capabilities=frozenset({"workspace_write"}), risk="write",
    ))
    approvals = ApprovalStore(tmp_path / "state.db")
    executor = ToolExecutor(
        registry, PermissionManager({"approval_capabilities": ["workspace_write"]}), approvals
    )

    pending = executor.execute("write_note", {})
    assert pending.status == "approval_required"
    assert approvals.get(pending.approval_id)["status"] == "pending"
    with pytest.raises(ToolPermissionError):
        executor.execute("write_note", {}, approval_id=pending.approval_id)

    approvals.decide(pending.approval_id, approved=True)
    result = executor.execute("write_note", {}, approval_id=pending.approval_id)
    assert result.output == {"written": True}
    assert approvals.get(pending.approval_id)["status"] == "used"
    with pytest.raises(ToolPermissionError):
        executor.execute("write_note", {}, approval_id=pending.approval_id)


def test_denied_capability_cannot_be_overridden_by_approval(tmp_path):
    registry = ToolRegistry()
    registry.register(ToolSpec(
        "dangerous", "Denied", {"type": "object", "properties": {}}, lambda _: None,
        capabilities=frozenset({"shell"}), risk="system",
    ))
    executor = ToolExecutor(
        registry, PermissionManager({"deny_capabilities": ["shell"],
                                     "approval_capabilities": ["shell"]}),
        ApprovalStore(tmp_path / "state.db"),
    )
    with pytest.raises(ToolPermissionError):
        executor.execute("dangerous", {})



def test_workspace_write_tools_require_approval_and_write_inside_workspace(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    registry = build_core_registry(workspace)
    approvals = ApprovalStore(tmp_path / "state.db")
    executor = ToolExecutor(registry, PermissionManager(), approvals)

    pending = executor.execute("write_text_file", {"path": "hello.txt", "content": "hello"})
    assert pending.status == "approval_required"
    assert not (workspace / "hello.txt").exists()
    approvals.decide(pending.approval_id, approved=True)
    result = executor.execute("write_text_file", {"path": "hello.txt", "content": "hello"},
                              approval_id=pending.approval_id)
    assert result.status == "completed"
    assert (workspace / "hello.txt").read_text(encoding="utf-8") == "hello"
    assert approvals.get(pending.approval_id)["status"] == "used"


def test_workspace_write_tools_reject_escape_and_oversized_content(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    registry = build_core_registry(workspace)
    approvals = ApprovalStore(tmp_path / "state.db")
    executor = ToolExecutor(registry, PermissionManager({"approval_capabilities": ["workspace_write"]}),
                            approvals)

    escaped = executor.execute("write_text_file", {"path": "../outside.txt", "content": "no"})
    assert escaped.status == "approval_required"
    approvals.decide(escaped.approval_id, approved=True)
    with pytest.raises(ToolPermissionError):
        executor.execute("write_text_file", {"path": "../outside.txt", "content": "no"},
                         approval_id=escaped.approval_id)
    with pytest.raises(ToolError):
        executor.execute("write_text_file", {"path": "large.txt", "content": "x" * (256 * 1024 + 1)})


def test_create_directory_is_approval_gated_and_workspace_scoped(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    registry = build_core_registry(workspace)
    approvals = ApprovalStore(tmp_path / "state.db")
    executor = ToolExecutor(registry, PermissionManager(), approvals)

    pending = executor.execute("create_directory", {"path": "project"})
    assert pending.status == "approval_required"
    approvals.decide(pending.approval_id, approved=True)
    result = executor.execute("create_directory", {"path": "project"},
                              approval_id=pending.approval_id)
    assert result.status == "completed"
    assert (workspace / "project").is_dir()
    escaped = executor.execute("create_directory", {"path": "../outside"})
    assert escaped.status == "approval_required"
    approvals.decide(escaped.approval_id, approved=True)
    with pytest.raises(ToolPermissionError):
        executor.execute("create_directory", {"path": "../outside"},
                         approval_id=escaped.approval_id)


def test_exact_text_patch_requires_approval_and_replaces_unique_fragment(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    target = workspace / "app.py"
    target.write_text("value = 1\\n", encoding="utf-8")
    registry = build_core_registry(workspace)
    approvals = ApprovalStore(tmp_path / "state.db")
    executor = ToolExecutor(registry, PermissionManager(), approvals)
    args = {"path": "app.py", "old_text": "value = 1", "new_text": "value = 2"}

    pending = executor.execute("apply_text_patch", args)
    assert pending.status == "approval_required"
    assert target.read_text(encoding="utf-8") == "value = 1\\n"
    approvals.decide(pending.approval_id, approved=True)
    result = executor.execute("apply_text_patch", args, approval_id=pending.approval_id)
    assert result.status == "completed"
    assert target.read_text(encoding="utf-8") == "value = 2\\n"


def test_exact_text_patch_rejects_missing_ambiguous_and_escaping_targets(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "app.py").write_text("same same", encoding="utf-8")
    registry = build_core_registry(workspace)
    executor = ToolExecutor(registry, PermissionManager({"approval_capabilities": ["workspace_write"]}),
                            ApprovalStore(tmp_path / "state.db"))
    ambiguous_args = {"path": "app.py", "old_text": "same", "new_text": "changed"}
    pending = executor.execute("apply_text_patch", ambiguous_args)
    approvals = executor.approvals
    approvals.decide(pending.approval_id, approved=True)
    with pytest.raises(ToolError, match="exactly once"):
        executor.execute("apply_text_patch", ambiguous_args, approval_id=pending.approval_id)

    escaping_args = {"path": "../outside.py", "old_text": "x", "new_text": "y"}
    pending = executor.execute("apply_text_patch", escaping_args)
    approvals.decide(pending.approval_id, approved=True)
    with pytest.raises(ToolPermissionError, match="escapes"):
        executor.execute("apply_text_patch", escaping_args, approval_id=pending.approval_id)


def test_research_search_tool_is_approval_gated_and_returns_source_provenance(tmp_path):
    class FakeResearch:
        def search(self, query, limit):
            return {
                "id": "run-1", "mode": "web", "provider": "fake",
                "source_count": 1, "notice": "Review sources.",
                "sources": [{
                    "id": "source-1", "title": "Example", "url": "https://example.org",
                    "snippet": "Unverified excerpt", "review_status": "pending",
                }],
            }

        def list_sources(self, review_status=None):
            return [{"id": "source-1", "review_status": "pending"}]

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    registry = build_core_registry(workspace, research_engine=FakeResearch())
    approvals = ApprovalStore(tmp_path / "state.db")
    executor = ToolExecutor(registry, PermissionManager(), approvals)
    args = {"query": "GENESIS research", "limit": 3}

    pending = executor.execute("research_search", args)
    assert pending.status == "approval_required"
    approvals.decide(pending.approval_id, approved=True)
    result = executor.execute("research_search", args, approval_id=pending.approval_id)
    assert result.output["provider"] == "fake"
    assert result.output["sources"][0]["review_status"] == "pending"
    assert approvals.get(pending.approval_id)["status"] == "used"


def test_research_sources_tool_is_local_read_only(tmp_path):
    class FakeResearch:
        def list_sources(self, review_status=None):
            return [{"id": "one", "review_status": review_status or "pending"}]

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    registry = build_core_registry(workspace, research_engine=FakeResearch())
    executor = ToolExecutor(registry, PermissionManager(), ApprovalStore(tmp_path / "state.db"))
    result = executor.execute("research_sources", {"review_status": "pending"})
    assert result.status == "completed"
    assert result.output == [{"id": "one", "review_status": "pending"}]



def test_python_file_write_includes_syntax_verification(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    registry = build_core_registry(workspace)
    approvals = ApprovalStore(tmp_path / "state.db")
    executor = ToolExecutor(registry, PermissionManager(), approvals)
    args = {"path": "hello.py", "content": 'print("Hello from GENESIS")\n'}

    pending = executor.execute("write_text_file", args)
    approvals.decide(pending.approval_id, approved=True)
    result = executor.execute("write_text_file", args, approval_id=pending.approval_id)

    assert result.output["verification"]["valid"] is True
    assert result.output["verification"]["check"] == "python_ast"


def test_python_file_write_reports_syntax_error_without_executing(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    registry = build_core_registry(workspace)
    approvals = ApprovalStore(tmp_path / "state.db")
    executor = ToolExecutor(registry, PermissionManager(), approvals)
    args = {"path": "broken.py", "content": "def broken(:\n    pass\n"}

    pending = executor.execute("write_text_file", args)
    approvals.decide(pending.approval_id, approved=True)
    result = executor.execute("write_text_file", args, approval_id=pending.approval_id)

    verification = result.output["verification"]
    assert verification["valid"] is False
    assert verification["line"] == 1
    assert verification["error"]


def test_verify_python_file_is_read_only_and_workspace_scoped(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "valid.py").write_text("value = 42\n", encoding="utf-8")
    registry = build_core_registry(workspace)
    executor = ToolExecutor(registry, PermissionManager(), ApprovalStore(tmp_path / "state.db"))

    result = executor.execute("verify_python_file", {"path": "valid.py"})
    assert result.status == "completed"
    assert result.output["valid"] is True
    with pytest.raises(ToolPermissionError):
        executor.execute("verify_python_file", {"path": "../outside.py"})
    with pytest.raises(ToolError, match="only accepts .py"):
        executor.execute("verify_python_file", {"path": "valid.txt"})
