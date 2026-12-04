import io

import pytest

from genesis_core import link, research
from genesis_core.config import get_search_settings, read_settings, set_model, set_search_settings
from genesis_core.native_runtime import build_command

PAGE = b"""<div class="result"><a rel="nofollow" class="result__a"
href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.org%2Fa&amp;rut=x">Exemple <b>A</b></a>
<a class="result__snippet" href="#">Un <b>extrait</b> utile.</a></div>
<a class="result__a" href="https://duckduckgo.com/y.js?ad=1">Pub</a>"""


class Response(io.BytesIO):
    status = 200


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("GENESIS_HOME", str(tmp_path))
    monkeypatch.setattr("genesis_core.config.DEFAULT_HOME", tmp_path, raising=False)
    monkeypatch.delenv("GENESIS_SEARCH_PROVIDER", raising=False)


def test_search_works_without_setup_and_offline_is_respected():
    assert get_search_settings()["provider"] == "duckduckgo"
    set_search_settings("offline")
    assert research.ResearchEngine.configured_provider() is None


def test_duckduckgo_results_are_parsed_and_adverts_dropped(monkeypatch):
    monkeypatch.setattr(research, "urlopen", lambda *a, **k: Response(PAGE))
    results = research.DuckDuckGoProvider().search("exemple")
    assert [(r["title"], r["url"], r["snippet"]) for r in results] == [
        ("Exemple A", "https://example.org/a", "Un extrait utile.")]


def test_duckduckgo_challenge_page_is_reported(monkeypatch):
    monkeypatch.setattr(research, "urlopen", lambda *a, **k: Response(b"<div class='anomaly-modal'></div>"))
    with pytest.raises(research.ResearchError, match="limiting"):
        research.DuckDuckGoProvider().search("x")


@pytest.mark.parametrize("url", ["http://8.8.8.8:8777", "https://192.168.1.2:8777", "http://example.com:80",
                                 "192.168.1.2"])
def test_link_refuses_non_local_addresses(url):
    with pytest.raises(link.LinkError):
        link.check_url(url)


def test_join_then_off_restores_the_earlier_model(monkeypatch):
    set_model("ollama", "qwen")
    monkeypatch.setattr(link, "_status", lambda *a: (200, {"model": "/m/big.gguf"}))
    assert link.join("192.168.1.2:8777", "secret") == "big.gguf"
    assert read_settings()["model"]["api_key"] == "secret"
    assert link.leave() and read_settings()["model"]["name"] == "qwen"


def test_wrong_key_changes_nothing(monkeypatch):
    monkeypatch.setattr(link, "_status", lambda *a: (401, {}))
    with pytest.raises(link.LinkError, match="refused"):
        link.join("192.168.1.2:8777", "bad")
    assert not read_settings().get("model")


class Engine:
    running = True

    def __init__(self):
        self.stopped = False

    def start(self, *a, **k):
        self.options = k

    def stop(self):
        self.stopped = True


@pytest.mark.parametrize("unauthenticated, safe", [(401, True), (200, False)])
def test_host_only_stays_open_when_the_key_is_enforced(tmp_path, monkeypatch, unauthenticated, safe):
    model = tmp_path / "m.gguf"
    model.write_bytes(b"x")
    monkeypatch.setattr(link, "_status", lambda *a: (unauthenticated, {}))
    engine, said = Engine(), []
    if safe:
        link.host(str(model), runtime=engine, wait=lambda: None, report=said.append)
        assert "genesis link join" in said[-1]
    else:
        with pytest.raises(link.LinkError, match="did not enforce"):
            link.host(str(model), runtime=engine, wait=lambda: None, report=said.append)
    assert engine.stopped and engine.options["key_file"]
    assert not engine.options["key_file"].exists()


def test_engine_stays_private_unless_linked():
    assert "127.0.0.1" in build_command("e", "m", 1)
