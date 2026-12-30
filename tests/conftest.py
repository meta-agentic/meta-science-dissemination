"""Shared fixtures for the corpus tests."""

from __future__ import annotations

from typing import Any

import pytest

from corpus import load_corpus, replay
from sci.config import Settings, load
from sci.store import Store

CORPUS = load_corpus()


@pytest.fixture
def settings() -> Settings:
    return load()


@pytest.fixture
def no_network(monkeypatch):
    def refuse(request: Any, *_: Any, **__: Any) -> None:
        raise AssertionError(f"live network call: {getattr(request, 'full_url', request)}")

    monkeypatch.setattr("urllib.request.urlopen", refuse)


@pytest.fixture
def analyse(tmp_path, monkeypatch, settings, no_network):
    """The real analysis path over one corpus entry, offline."""
    with Store(tmp_path / "sci.db") as store:
        yield lambda entry: replay(entry, store, settings, monkeypatch)


@pytest.fixture(params=CORPUS, ids=lambda entry: entry["item"]["doi"].rsplit(".", 1)[-1])
def entry(request) -> dict[str, Any]:
    return request.param
