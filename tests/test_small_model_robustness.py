import json
from types import SimpleNamespace

from genesis_core import adapters
from genesis_core.adapters import ChatAdapter, ModelConfig
from genesis_core.agent import (
    NO_SOURCE_NOTE,
    NO_TOOL_NOTE,
    AgentRuntime,
    _decode_action,
    _needs_grounding,
)
from genesis_core.knowledge import KnowledgeStore
from genesis_core.research import ResearchEngine
from genesis_core.state import StateStore
from genesis_core.tools import (
    ApprovalStore,
    PermissionManager,
    ToolExecutor,
    build_core_registry,
)


class Adapter:
    config = SimpleNamespace(provider="fake", model="tiny")

    def __init__(self, responses, json_mode=False):
        self.responses = list(responses)
        self.supports_json_mode = json_mode
        self.options = []

    def chat(self, messages, **options):
        self.options.append(options)
        return self.responses.pop(0)


def runtime(tmp_path, adapter, with_tools=False):
    store = StateStore(tmp_path / "genesis.db")
    executor = None
    if with_tools:
        workspace = tmp_path / "ws"
        workspace.mkdir()
        executor = ToolExecutor(
            build_core_registry(workspace), PermissionManager(), ApprovalStore(store.database_path)
        )
    return store, AgentRuntime(store=store, adapter=adapter, tool_executor=executor)


def test_json_mode_is_sent_to_ollama_and_llama_cpp_only(monkeypatch):
    seen = {}

    def fake_post(url, payload, headers, timeout):
        seen["payload"] = payload
        return {"message": {"content": "{}"}, "choices": [{"message": {"content": "{}"}}]}

    monkeypatch.setattr(adapters, "_post_json", fake_post)
    ChatAdapter(ModelConfig("ollama", "http://x", "m")).chat([], json_mode=True)
    assert seen["payload"]["format"] == "json"
    ChatAdapter(ModelConfig("llama_cpp", "http://x", "m")).chat([], json_mode=True)
    assert seen["payload"]["response_format"] == {"type": "json_object"}
    ChatAdapter(ModelConfig("lm_studio", "http://x", "m")).chat([], json_mode=True)
    assert "format" not in seen["payload"] and "response_format" not in seen["payload"]
    ChatAdapter(ModelConfig("ollama", "http://x", "m")).chat([])
    assert "format" not in seen["payload"]


def test_agent_requests_json_mode_only_when_tools_exist(tmp_path):
    adapter = Adapter([json.dumps({"action": "final", "message": "ok"})], json_mode=True)
    store, agent = runtime(tmp_path, adapter, with_tools=True)
    agent.chat(store.create_session()["id"], "salut")
    assert adapter.options == [{"json_mode": True}]

    plain = Adapter(["bonjour"], json_mode=True)
    (tmp_path / "b").mkdir()
    store, agent = runtime(tmp_path / "b", plain)
    agent.chat(store.create_session()["id"], "salut")
    assert plain.options == [{}]


def test_message_only_json_is_treated_as_final_answer():
    assert _decode_action('{"response": "Bonjour"}') == {"action": "final", "message": "Bonjour"}
    assert _decode_action('{"answer": "42"}')["message"] == "42"


def test_agent_allows_two_format_corrections(tmp_path):
    adapter = Adapter([
        json.dumps({"action": "banana"}),
        json.dumps({"action": "pear"}),
        json.dumps({"action": "final", "message": "Fini."}),
    ])
    store, agent = runtime(tmp_path, adapter, with_tools=True)
    reply = agent.chat(store.create_session()["id"], "salut")
    assert reply.assistant_message["content"] == "Fini."


def test_claim_of_file_creation_without_tool_is_flagged(tmp_path):
    adapter = Adapter(["J'ai créé le fichier hello.py dans votre workspace."])
    store, agent = runtime(tmp_path, adapter)
    streamed = []
    reply = agent.chat(
        store.create_session()["id"], "Crée un fichier hello.py", on_token=streamed.append
    )
    assert NO_TOOL_NOTE in reply.assistant_message["content"]
    assert any(item.get("detail") == "action_claim_without_tool" for item in reply.activity)


def test_honest_plain_answer_gets_no_warning(tmp_path):
    adapter = Adapter(["Bonjour, comment puis-je aider ?"])
    store, agent = runtime(tmp_path, adapter)
    reply = agent.chat(store.create_session()["id"], "salut")
    assert reply.assistant_message["content"] == "Bonjour, comment puis-je aider ?"
    assert reply.activity == []


def test_recent_fact_question_without_source_is_marked_unverified(tmp_path):
    adapter = Adapter(["Liverpool a gagné 2-0."])
    store, agent = runtime(tmp_path, adapter)
    reply = agent.chat(store.create_session()["id"], "quelle est la dernière finale de la ligue des champions")
    assert reply.assistant_message["content"].endswith(NO_SOURCE_NOTE)


def test_recent_fact_question_with_local_source_is_not_flagged(tmp_path):
    adapter = Adapter(["Selon la note, la dernière finale a été gagnée par Paris."])
    store, agent = runtime(tmp_path, adapter)
    KnowledgeStore(store).ingest_text(
        "Note finale", "La dernière finale de la ligue des champions a été gagnée par Paris.",
    )
    reply = agent.chat(store.create_session()["id"], "dernière finale ligue des champions")
    assert NO_SOURCE_NOTE not in reply.assistant_message["content"]


class RecordingAdapter:
    """Captures the full message list sent to the model so prompts can be asserted."""
    config = SimpleNamespace(provider="fake", model="tiny")
    supports_json_mode = False

    def __init__(self, response: str):
        self.response = response
        self.seen: list[list[dict]] = []

    def chat(self, messages, **options):
        self.seen.append(messages)
        return self.response


def runtime_with_research(tmp_path, adapter):
    store = StateStore(tmp_path / "genesis.db")
    workspace = tmp_path / "ws"
    workspace.mkdir()
    executor = ToolExecutor(
        build_core_registry(workspace, research_engine=ResearchEngine(store, KnowledgeStore(store))),
        PermissionManager(), ApprovalStore(store.database_path),
    )
    return store, AgentRuntime(store=store, adapter=adapter, tool_executor=executor)


def test_needs_grounding_catches_research_and_who_is_phrasings():
    assert _needs_grounding("tu connais lamine yamal ?")
    assert _needs_grounding("fait des recherches sur lui")
    assert _needs_grounding("qui est lamine yamal")
    assert _needs_grounding("parle-moi de lamine yamal")
    assert _needs_grounding("ou joue-t-il actuellement ?")
    assert not _needs_grounding("salut")
    assert not _needs_grounding("cree un fichier test.txt")


def test_grounding_gap_encourages_research_when_research_search_is_available(tmp_path):
    adapter = RecordingAdapter(json.dumps({"action": "final", "message": "Je ne sais pas."}))
    store, agent = runtime_with_research(tmp_path, adapter)
    agent.chat(store.create_session()["id"], "qui est lamine yamal ?")
    messages = adapter.seen[0]
    # messages[0] is the system prompt; messages[1] is the grounding gap guidance.
    grounding = messages[1]["content"]
    assert "research_search" in grounding
    assert "no web access" not in grounding.lower()


def test_grounding_gap_keeps_no_web_access_message_when_research_is_unavailable(tmp_path):
    adapter = RecordingAdapter("Je ne sais pas.")
    store, agent = runtime(tmp_path, adapter)  # no tools, so no research_search
    agent.chat(store.create_session()["id"], "qui est lamine yamal ?")
    messages = adapter.seen[0]
    grounding = messages[1]["content"]
    assert "no web access" in grounding.lower()
    assert "research_search" not in grounding


def test_auto_research_runs_when_factual_and_interactive(tmp_path):
    adapter = RecordingAdapter(json.dumps({"action": "final", "message": "Selon les sources, Messi joue a l'Inter Miami."}))
    store, agent = runtime_with_research(tmp_path, adapter)
    approvals = []

    def on_approval(req):
        approvals.append(req["tool"])
        return True

    reply = agent.chat(store.create_session()["id"], "qui est messi ?", on_approval=on_approval)
    assert approvals == ["research_search"]
    assert any(item.get("tool") == "research_search" and item.get("status") == "completed" for item in reply.activity)
    assert any("RESEARCH RESULTS" in m["content"] for m in adapter.seen[0])


def test_auto_research_denied_keeps_honest_message_and_no_results(tmp_path):
    adapter = RecordingAdapter(json.dumps({"action": "final", "message": "Je ne peux pas verifier."}))
    store, agent = runtime_with_research(tmp_path, adapter)

    def on_approval(req):
        return False

    reply = agent.chat(store.create_session()["id"], "qui est messi ?", on_approval=on_approval)
    assert any(item.get("tool") == "research_search" and item.get("status") == "denied" for item in reply.activity)
    assert not any("RESEARCH RESULTS" in m["content"] for m in adapter.seen[0])
    assert "declined" in adapter.seen[0][1]["content"].lower()
