import base64
import json

import pytest

from genesis_core import explorer
from genesis_core import explorer_sources as xs
from genesis_core.research import ResearchEngine
from genesis_core.state import StateStore

README = "# Cool\n![badge](https://x/y.svg)\n[Docs](https://d) **learn** FastAPI\n```\ncode\n```"
WATCH = 'x"captionTracks":[{"baseUrl":"https://www.youtube.com/api/timedtext?v=abcdefghijk&lang=de","languageCode":"de"},' \
        '{"baseUrl":"https://www.youtube.com/api/timedtext?v=abcdefghijk&lang=en","languageCode":"en"}],"y'
XML = '<transcript><text start="0">Hello &amp;amp; welcome</text><text start="2">to FastAPI</text></transcript>'


def fake_fetch(url):
    if "search/repositories" in url:
        return json.dumps({"items": [{"full_name": "a/b", "description": "A tutorial", "stargazers_count": 42},
                                     {"full_name": "bad name", "description": "x"}]})
    if url.endswith("/readme"):
        return json.dumps({"content": base64.b64encode(README.encode()).decode()})
    if "watch?v=" in url:
        return WATCH
    if "timedtext" in url:
        assert "lang=en" in url
        return XML
    raise xs.SourceError("unexpected " + url)


class Search:
    name = "fake"

    def search(self, query, limit=8):
        return [
            {"title": "FastAPI tutorial", "url": "https://www.youtube.com/watch?v=abcdefghijk", "snippet": "video", "provider": "fake"},
            {"title": "Dup", "url": "https://youtu.be/abcdefghijk", "snippet": "dup", "provider": "fake"},
            {"title": "Not a video", "url": "https://www.youtube.com/@channel", "snippet": "x", "provider": "fake"},
            {"title": "Other site", "url": "https://example.org/a", "snippet": "web page", "provider": "fake"},
        ]


def test_github_items_read_readme_and_skip_bad_names():
    items = xs.github_items("fastapi", 5, fake_fetch)
    assert len(items) == 1 and items[0]["url"] == "https://github.com/a/b" and "42 stars" in items[0]["title"]
    assert "learn FastAPI" in items[0]["snippet"] and "badge" not in items[0]["snippet"] and "code" not in items[0]["snippet"]


def test_video_ids_and_caption_choice():
    assert xs.video_id("https://youtu.be/abcdefghijk") == "abcdefghijk"
    assert xs.video_id("https://www.youtube.com/watch?v=abcdefghijk&t=3") == "abcdefghijk"
    assert xs.video_id("https://www.youtube.com/@channel") is None
    assert xs.video_id("https://evil.example/watch?v=abcdefghijk") is None
    assert xs.parse_caption_url(WATCH).endswith("lang=en")
    assert xs.parse_caption_url("no captions here") is None


def test_youtube_items_dedupe_and_include_captions():
    items = xs.youtube_items("fastapi", 5, Search(), fake_fetch)
    assert len(items) == 1
    assert "CAPTIONS: Hello & welcome to FastAPI" in items[0]["snippet"]


def test_youtube_without_provider_and_hosts_are_allow_listed():
    with pytest.raises(xs.SourceError):
        xs.youtube_items("x", 3, None)
    for bad in ("http://api.github.com/x", "https://evil.example/x", "https://localhost/x"):
        with pytest.raises(xs.SourceError):
            xs.fetch_text(bad)


@pytest.fixture
def engine(tmp_path, monkeypatch):
    monkeypatch.setenv("GENESIS_HOME", str(tmp_path))
    state = StateStore(tmp_path / "s.db")
    return explorer.ExplorerEngine(state, research=ResearchEngine(state, provider=Search()), fetch=fake_fetch)


def test_topic_with_all_sources_merges_and_labels_origins(engine):
    topic = engine.add_topic("Learn FastAPI", "fastapi tutorial", sources=["web", "youtube", "github"])
    assert topic["sources"] == ["web", "youtube", "github"]
    engine.run_topic(topic["id"], manual=True)
    note = engine.inbox()[0]
    assert {s["origin"] for s in note["sources"]} == {"web", "youtube", "github"}
    assert [s["n"] for s in note["sources"]] == list(range(1, len(note["sources"]) + 1))


def test_one_failing_source_does_not_lose_the_others(engine):
    def flaky(url):
        if "api.github.com" in url:
            raise xs.SourceError("rate limited")
        return fake_fetch(url)

    engine.fetch = flaky
    topic = engine.add_topic("Mixed", "fastapi", sources=["web", "github"])
    engine.run_topic(topic["id"], manual=True)
    assert {s["origin"] for s in engine.inbox()[0]["sources"]} == {"web"}
    assert any(r["action"] == "source_failed" for r in engine.audit.list())


def test_all_sources_failing_raises_and_audits(tmp_path, monkeypatch):
    monkeypatch.setenv("GENESIS_HOME", str(tmp_path))
    state = StateStore(tmp_path / "s.db")
    engine = explorer.ExplorerEngine(state, research=ResearchEngine(state), fetch=lambda url: (_ for _ in ()).throw(xs.SourceError("down")))
    topic = engine.add_topic("Only github", "x", sources=["github"])
    with pytest.raises(explorer.ExplorerError):
        engine.run_topic(topic["id"], manual=True)
    assert engine.audit.list()[0]["status"] == "skipped"


def test_invalid_sources_and_old_topics_default_to_web(engine):
    with pytest.raises(explorer.ExplorerError):
        engine.add_topic("x", "y", sources=["tiktok"])
    with pytest.raises(explorer.ExplorerError):
        engine.add_topic("x", "y", sources=[])
    assert all(t["sources"] for t in engine.list_topics())
