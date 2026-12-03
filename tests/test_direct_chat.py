from genesis_core.adapters import ChatAdapter
from genesis_core.agent import AgentRuntime
from genesis_core.adapters import ModelConfig
from genesis_core.state import StateStore
from genesis_core.tools import ApprovalStore, PermissionManager, ToolExecutor, build_core_registry


class Recorder:
    direct_chat = True
    supports_json_mode = True

    def __init__(self):
        self.calls = []
        self.config = ModelConfig(provider="llama_cpp", model="m", base_url="http://127.0.0.1:1")

    def chat(self, messages, **options):
        self.calls.append((messages, options))
        return "Bonjour !"


def runtime(tmp_path):
    store = StateStore(tmp_path / "s.db")
    executor = ToolExecutor(build_core_registry(tmp_path / "ws"), PermissionManager(),
                            ApprovalStore(store.database_path))
    adapter = Recorder()
    return AgentRuntime(store, adapter, tool_executor=executor), adapter, store.create_session()["id"]


def test_small_talk_skips_the_tool_protocol(tmp_path):
    agent, adapter, session = runtime(tmp_path)
    agent.chat(session, "explique-moi la photosynthèse")
    messages, options = adapter.calls[0]
    assert options == {}
    assert [m["role"] for m in messages] == ["system", "user"]
    assert "AGENT PROTOCOL" not in messages[0]["content"]


def test_file_requests_and_their_follow_up_keep_the_tools(tmp_path):
    agent, adapter, session = runtime(tmp_path)
    agent.chat(session, "crée un fichier notes.md")
    agent.chat(session, "oui vas-y")
    for messages, options in adapter.calls:
        assert options == {"json_mode": True}
        assert any("AGENT PROTOCOL" in m["content"] for m in messages)


def test_local_runtimes_get_conservative_sampling():
    adapter = ChatAdapter(ModelConfig(provider="llama_cpp", model="m", base_url="http://x"))
    assert adapter._tune({}, False)["temperature"] == 0.3
    remote = ChatAdapter(ModelConfig(provider="openai_compatible", model="m", base_url="http://x"))
    assert remote._tune({}, False) == {} and not remote.direct_chat
