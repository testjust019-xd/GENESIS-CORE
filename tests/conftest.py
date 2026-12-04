import pytest


@pytest.fixture(autouse=True)
def _no_real_web_search(monkeypatch):
    """Tests never query a real search engine unless they pick a provider themselves."""
    monkeypatch.setenv("GENESIS_SEARCH_PROVIDER", "offline")
