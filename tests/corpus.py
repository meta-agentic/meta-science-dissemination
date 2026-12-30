"""The stored news corpus, and the analysis path run over it offline.

Each file in `fixtures/` holds one news item, every catalogue answer its
binding asked for, and the claims the model proposed for it. The capture tool
(`scripts/capture_fixtures.py`) writes them; nothing here touches a network.
"""

from __future__ import annotations

import json
import urllib.parse
from pathlib import Path
from typing import Any

from sci import abstracts
from sci.config import Settings
from sci.llm import LLM
from sci.pipeline import analyse_item
from sci.store import Analysis, Item, Store

FIXTURES = Path(__file__).parent / "fixtures"

_CATALOGUES = {urllib.parse.urlsplit(url).netloc: name for name, url in (
    ("openalex", abstracts.OPENALEX), ("crossref", abstracts.CROSSREF),
    ("europepmc", abstracts.EUROPE_PMC), ("semanticscholar", abstracts.SEMANTIC_SCHOLAR),
)}


def response_key(url: str) -> str:
    """Name a request by what it asks, so that rewording a query or resizing a
    page does not invalidate the corpus."""
    parts = urllib.parse.urlsplit(url)
    name = _CATALOGUES[parts.netloc]
    query = urllib.parse.parse_qs(parts.query)
    if "search" in query or "query.bibliographic" in query:
        return f"{name} search"
    subject = query["query"][0] if name == "europepmc" else urllib.parse.unquote(parts.path)
    return f"{name} {subject[subject.index('10.'):].strip(chr(34)).lower()}"


def load_corpus() -> list[dict[str, Any]]:
    return [json.loads(path.read_text(encoding="utf-8"))
            for path in sorted(FIXTURES.glob("*.json"))]


def replay(entry: dict[str, Any], store: Store, settings: Settings, patch: Any) -> Analysis:
    """Run the real analysis path over one stored item."""
    def get_json(url: str, **_: Any) -> dict[str, Any]:
        key = response_key(url)
        if key not in entry["responses"]:
            # Not a miss: binding now asks something it did not ask at capture.
            raise AssertionError(f"{entry['item']['doi']}: '{key}' was never captured; "
                                 "run scripts/capture_fixtures.py")
        return entry["responses"][key]

    patch.setattr(abstracts, "get_json", get_json)
    patch.setattr(LLM, "complete_json", lambda *_, **__: entry["proposals"])
    return analyse_item(Item(**entry["item"]), store, settings, LLM())
