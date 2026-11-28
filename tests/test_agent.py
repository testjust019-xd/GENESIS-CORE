from types import SimpleNamespace

from genesis_core.agent import AgentRuntime
from genesis_core.state import StateStore


class FakeAdapter:
    config = SimpleNamespace(provider="fake-local", model="test-model")

    def __init__(self):
        self.seen_messages = []

    def chat(self, messages):
        self.seen_messages = messages
        return "Hello from the GENESIS test model."


def test_agent_persists_user_and_assistant_messages(tmp_path):
    store = StateStore(tmp_path / "genesis.db")
    session = store.create_session()
    adapter = FakeAdapter()
    runtime = AgentRuntime(store=store, adapter=adapter)

    reply = runtime.chat(session["id"], "Hello GENESIS")

    assert reply.provider == "fake-local"
    assert reply.model == "test-model"
    assert reply.assistant_message["content"] == "Hello from the GENESIS test model."
    messages = store.list_messages(session["id"])
    assert [item["role"] for item in messages] == ["user", "assistant"]
    assert messages[0]["content"] == "Hello GENESIS"


def test_agent_includes_recent_conversation_context(tmp_path):
    store = StateStore(tmp_path / "genesis.db")
    session = store.create_session()
    store.add_message(session["id"], "user", "Earlier context")
    store.add_message(session["id"], "assistant", "Earlier answer")
    adapter = FakeAdapter()

    AgentRuntime(store=store, adapter=adapter).chat(session["id"], "Continue")

    assert adapter.seen_messages[0]["role"] == "system"
    assert adapter.seen_messages[-3]["content"] == "Earlier context"
    assert adapter.seen_messages[-2]["content"] == "Earlier answer"
    assert adapter.seen_messages[-1]["content"] == "Continue"



def test_agent_injects_relevant_managed_memory(tmp_path):
    from genesis_core.memory import MemoryStore

    store = StateStore(tmp_path / "genesis.db")
    session = store.create_session()
    memories = MemoryStore(store)
    memories.add(
        "semantic", "The GENESIS workspace is stored in SQLite.",
        source_type="user", source_ref="manual note", confidence=0.9,
    )
    adapter = FakeAdapter()

    AgentRuntime(store=store, adapter=adapter, memory_store=memories).chat(
        session["id"], "Where is the GENESIS workspace stored?"
    )

    recalled = [m["content"] for m in adapter.seen_messages if "RECALLED GENESIS MEMORY" in m["content"]]
    assert len(recalled) == 1
    assert "stored in SQLite" in recalled[0]
    assert "manual note" in recalled[0]


def test_agent_injects_relevant_local_knowledge_with_citation(tmp_path):
    from genesis_core.knowledge import KnowledgeStore

    store = StateStore(tmp_path / "genesis.db")
    session = store.create_session()
    knowledge = KnowledgeStore(store)
    knowledge.ingest_text(
        "GENESIS architecture",
        "GENESIS uses SQLite to store persistent local conversation state.",
        "docs/architecture.md",
    )
    adapter = FakeAdapter()

    AgentRuntime(store=store, adapter=adapter, knowledge_store=knowledge).chat(
        session["id"], "How does GENESIS store local conversation state?"
    )

    recalled = [
        m["content"] for m in adapter.seen_messages
        if "RETRIEVED GENESIS KNOWLEDGE" in m["content"]
    ]
    assert len(recalled) == 1
    assert "SQLite" in recalled[0]
    assert "docs/architecture.md" in recalled[0]
    assert "chunk" in recalled[0]



class SequenceAdapter:
    config = SimpleNamespace(provider="fake-local", model="sequence-test")

    def __init__(self, responses):
        self.responses = list(responses)
        self.seen_messages = []

    def chat(self, messages):
        self.seen_messages.append(list(messages))
        return self.responses.pop(0)


def test_decode_action_normalizes_common_local_model_formats():
    from genesis_core.agent import _decode_action

    action = _decode_action(
        '```json\n{"action":"create_file","path":"hello.py","content":"print(1)"}\n```'
    )
    assert action == {
        "action": "tool", "tool": "write_text_file",
        "arguments": {"path": "hello.py", "content": "print(1)"},
    }

    action = _decode_action(
        '{"action":"tool_call","name":"write_text_file","parameters":'
        '{"path":"hello.py","content":"print(1)"}}'
    )
    assert action["tool"] == "write_text_file"
    assert action["arguments"]["path"] == "hello.py"


def test_agent_creates_file_from_direct_model_action_after_approval(tmp_path):
    from genesis_core.tools import ApprovalStore, PermissionManager, ToolExecutor, build_core_registry

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    store = StateStore(tmp_path / "genesis.db")
    session = store.create_session()
    adapter = SequenceAdapter([
        '{"action":"create_file","path":"hello.py","content":"print(\\"Hello from GENESIS\\")\\n"}',
        '{"action":"final","message":"hello.py a été créé et vérifié."}',
    ])
    approvals = ApprovalStore(store.database_path)
    executor = ToolExecutor(build_core_registry(workspace), PermissionManager(), approvals)
    runtime = AgentRuntime(store=store, adapter=adapter, tool_executor=executor)

    reply = runtime.chat(session["id"], "Crée hello.py", on_approval=lambda request: True)

    assert (workspace / "hello.py").read_text(encoding="utf-8") == 'print("Hello from GENESIS")\n'
    assert any(event.get("status") == "completed" for event in reply.activity)
    assert "créé et vérifié" in reply.assistant_message["content"]


def test_agent_retries_once_after_unsupported_action_format(tmp_path):
    from genesis_core.tools import ApprovalStore, PermissionManager, ToolExecutor, build_core_registry

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    store = StateStore(tmp_path / "genesis.db")
    session = store.create_session()
    adapter = SequenceAdapter([
        '{"action":"invented_operation","payload":{}}',
        '{"action":"final","message":"Je peux répondre sans outil."}',
    ])
    executor = ToolExecutor(
        build_core_registry(workspace), PermissionManager(), ApprovalStore(store.database_path)
    )
    AgentRuntime(store=store, adapter=adapter, tool_executor=executor).chat(session["id"], "Salut")

    assert len(adapter.seen_messages) == 2
    assert "ACTION FORMAT ERROR" in adapter.seen_messages[1][-1]["content"]


def test_decode_action_accepts_registered_tool_name_as_action():
    from genesis_core.agent import _decode_action

    action = _decode_action(
        '{"action":"write_text_file","path":"hello.py","content":"print(1)"}',
        {"write_text_file", "verify_python_file"},
    )
    assert action == {
        "action": "tool",
        "tool": "write_text_file",
        "arguments": {"path": "hello.py", "content": "print(1)"},
    }


def test_decode_action_accepts_registered_verification_tool_as_action():
    from genesis_core.agent import _decode_action

    action = _decode_action(
        '{"action":"verify_python_file","path":"hello.py"}',
        {"write_text_file", "verify_python_file"},
    )
    assert action == {
        "action": "tool",
        "tool": "verify_python_file",
        "arguments": {"path": "hello.py"},
    }
