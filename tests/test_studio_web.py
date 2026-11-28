from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

fastapi = pytest.importorskip("fastapi")

from fastapi import HTTPException  # noqa: E402

from genesis_core import web  # noqa: E402
from genesis_core.state import StateStore  # noqa: E402


def test_root_serves_studio_shell():
    response = web.studio()
    assert str(response.path).endswith("static/studio/index.html")
    html = response.path.read_text(encoding="utf-8")
    assert 'id="input"' in html
    assert "cdn" not in html.lower()  # offline: no third-party assets


def test_studio_assets_are_whitelisted():
    assert web.studio_asset("studio.css").media_type.startswith("text/css")
    assert web.studio_asset("studio.js").media_type.startswith("text/javascript") or \
        web.studio_asset("studio.js").media_type.startswith("application/javascript")
    for bad in ("../web.py", "index.html", "secret.txt", "..%2Fweb.py"):
        with pytest.raises(HTTPException) as err:
            web.studio_asset(bad)
        assert err.value.status_code == 404


def test_classic_keeps_previous_interface():
    assert "GENESIS Studio" in web.classic_studio()


def test_evolution_summary_shape():
    data = web.evolution()
    assert set(data) == {"timeline", "runs", "counts"}
    assert set(data["counts"]) == {"skills_active", "memories", "documents"}


def test_skill_evidence_unknown_skill_is_404():
    with pytest.raises(HTTPException) as err:
        web.skill_evidence("does-not-exist")
    assert err.value.status_code == 404


def test_stream_forwards_activity_events(tmp_path, monkeypatch):
    state = StateStore(tmp_path / "activity.db")
    session = state.create_session()
    monkeypatch.setattr(web, "store", state)

    class FakeAgent:
        def chat(self, session_id, content, on_token=None, on_activity=None, on_approval=None):
            user = state.add_message(session_id, "user", content)
            if on_activity:
                on_activity({"tool": "read_text_file", "status": "ok"})
            assistant = state.add_message(session_id, "assistant", "done")
            return SimpleNamespace(user_message=user, assistant_message=assistant,
                                   provider="fake", model="m", activity=[])

    monkeypatch.setattr(web, "agent", FakeAgent())
    response = web.stream_message(session["id"], web.MessageInput(content="Hi"))

    async def collect():
        return [frame async for frame in response.body_iterator]

    body = "".join(asyncio.run(collect()))
    assert '"type": "activity"' in body
    assert "read_text_file" in body
    assert '"type": "done"' in body



def test_evolution_api_proposes_reviewable_skill_draft(tmp_path, monkeypatch):
    from genesis_core.evolution import EvolutionEngine
    from genesis_core.experience import ExperienceStore
    from genesis_core.skills import SkillStore

    state = StateStore(tmp_path / "evolution-api.db")
    experiences = ExperienceStore(state)
    skills = SkillStore(state.database_path, set())
    engine = EvolutionEngine(state, experiences)
    for task_id in ("one", "two"):
        experiences.capture_task_result(
            mission_id="mission-" + task_id,
            task_id=task_id,
            title="Check runtime",
            objective="Verify local runtime",
            instructions="Inspect the local model endpoint.",
            outcome="completed",
            result="Endpoint responded.",
            observer_summary="The observer confirmed the endpoint response.",
            confidence=0.9,
        )
    monkeypatch.setattr(web, "evolution_engine", engine)
    monkeypatch.setattr(web, "skill_store", skills)

    result = web.analyze_evolution(web.EvolutionAnalyzeInput())
    proposal = result["proposals"][0]
    assert proposal["evidence_count"] == 2
    assert web.list_evolution_proposals()["count"] == 1

    with pytest.raises(HTTPException) as err:
        web.promote_evolution_proposal(proposal["id"])
    assert err.value.status_code == 422

    reviewed = web.review_evolution_proposal(
        proposal["id"], web.EvolutionDecisionInput(decision="accept", note="Checked.")
    )
    assert reviewed["proposal"]["status"] == "accepted"
    draft = web.promote_evolution_proposal(proposal["id"])
    assert draft["skill"]["status"] == "draft"


def test_inline_approval_unblocks_agent_thread():
    import threading

    result = {}
    thread = threading.Thread(
        target=lambda: result.update(ok=web._wait_inline_decision("apr-1", timeout=5))
    )
    thread.start()
    for _ in range(100):
        if "apr-1" in web._inline_approvals:
            break
        threading.Event().wait(0.02)
    waiter = web._inline_approvals["apr-1"]
    waiter["approved"] = True
    waiter["event"].set()
    thread.join(5)
    assert result["ok"] is True
    assert "apr-1" not in web._inline_approvals


def test_inline_approval_times_out_as_denied():
    assert web._wait_inline_decision("apr-2", timeout=0.05) is False
    assert "apr-2" not in web._inline_approvals


def test_benchmark_endpoint_reports_model_errors(monkeypatch):
    def boom(*args, **kwargs):
        raise web.ModelError("no model running")

    monkeypatch.setattr(web.evaluation_engine, "run_suite", boom)
    with pytest.raises(HTTPException) as err:
        web.run_benchmark()
    assert err.value.status_code == 503
    # the lock is released so a later run is possible
    assert web._benchmark_lock.acquire(blocking=False)
    web._benchmark_lock.release()
