"""Abstract resolution: a DOI in, text plus the catalogue that supplied it out.

The abstract is the only text a claim may be verified against, so it must not
depend on one catalogue's coverage. Four open, key-free catalogues are asked in
a fixed order and the first non-empty answer wins (ADR-006).

The chain is the retry. A hop that times out, refuses, or answers with
something unreadable is a miss, and the walk moves to the next catalogue; no
hop is asked twice (ADR-008). Which candidates deserve a walk, and how many,
is the binder's decision and not this module's.
"""

from __future__ import annotations

import http.client
import json
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable

from .textutil import strip_html

OPENALEX = "https://api.openalex.org/works"
CROSSREF = "https://api.crossref.org/works"
EUROPE_PMC = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
SEMANTIC_SCHOLAR = "https://api.semanticscholar.org/graph/v1/paper"

_DOI_PREFIXES = ("https://doi.org/", "http://doi.org/", "doi:")

# When each host was last called, on the monotonic clock. Module-level because
# politeness is owed to the host across items, not only within one walk.
_last_call: dict[str, float] = {}


@dataclass(frozen=True)
class Resolution:
    """What the chain found. Both fields are empty when every hop missed."""

    text: str = ""
    source: str = ""


def _wait_for(host: str, delay: float) -> None:
    previous = _last_call.get(host)
    if previous is not None:
        remaining = delay - (time.monotonic() - previous)
        if remaining > 0:
            time.sleep(remaining)
    _last_call[host] = time.monotonic()


def get_json(url: str, *, user_agent: str, timeout: int, delay: float) -> dict[str, Any]:
    """Fetch one JSON object, or `{}` when the catalogue cannot supply one.

    A catalogue being unreachable must degrade to "nothing found" rather than
    abort the run, because another catalogue may still answer.
    """
    _wait_for(urllib.parse.urlsplit(url).netloc, delay)
    request = urllib.request.Request(
        url, headers={"User-Agent": user_agent, "Accept": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            if response.status != 200:
                return {}
            payload = json.loads(response.read().decode("utf-8"))
    except (OSError, http.client.HTTPException, ValueError):
        # OSError covers URLError, timeouts and dropped connections; ValueError
        # covers malformed JSON and undecodable bytes.
        return {}
    return payload if isinstance(payload, dict) else {}


def from_inverted_index(index: dict[str, list[int]] | None) -> str:
    """OpenAlex stores abstracts as {word: [positions]}. Rebuild the prose."""
    if not index:
        return ""
    positions: list[tuple[int, str]] = []
    for word, spots in index.items():
        positions.extend((spot, word) for spot in spots)
    positions.sort()
    return " ".join(word for _, word in positions)


def text_length(text: str | None) -> int:
    """Characters of prose, without markup or layout whitespace."""
    return len(" ".join(strip_html(text or "").split()))


def bare_doi(doi: str | None) -> str:
    """The DOI without a resolver prefix, or an empty string."""
    text = (doi or "").strip()
    for prefix in _DOI_PREFIXES:
        if text.lower().startswith(prefix):
            return text[len(prefix):]
    return text


Fetch = Callable[[str], dict[str, Any]]


def _openalex(doi: str, fetch: Fetch) -> str:
    key = urllib.parse.quote(doi, safe="/")
    work = fetch(f"{OPENALEX}/doi:{key}?select=abstract_inverted_index")
    return from_inverted_index(work.get("abstract_inverted_index"))


def _crossref(doi: str, fetch: Fetch) -> str:
    work = fetch(f"{CROSSREF}/{urllib.parse.quote(doi, safe='')}")
    return (work.get("message") or {}).get("abstract") or ""


def _europe_pmc(doi: str, fetch: Fetch) -> str:
    query = urllib.parse.urlencode({
        "query": 'DOI:"{}"'.format(doi.replace('"', "")),
        "format": "json",
        "resultType": "core",
    })
    results = (fetch(f"{EUROPE_PMC}?{query}").get("resultList") or {}).get("result") or []
    # This is a search, not a lookup by key, so the DOI is checked: another
    # paper's abstract would be worse than none.
    for result in results:
        if bare_doi(result.get("doi")).lower() == doi.lower() and result.get("abstractText"):
            return result["abstractText"]
    return ""


def _semantic_scholar(doi: str, fetch: Fetch) -> str:
    key = urllib.parse.quote(doi, safe="/")
    return fetch(f"{SEMANTIC_SCHOLAR}/DOI:{key}?fields=abstract").get("abstract") or ""


# The order of ADR-006. The names are what the ledger records.
CHAIN: tuple[tuple[str, Callable[[str, Fetch], str]], ...] = (
    ("openalex", _openalex),
    ("crossref", _crossref),
    ("europepmc", _europe_pmc),
    ("semanticscholar", _semantic_scholar),
)


def resolve(doi: str | None, *, skip: str, min_chars: int, user_agent: str,
            timeout: int, delay: float) -> Resolution:
    """Walk the chain for one DOI and stop at the first usable abstract.

    Text shorter than `min_chars` is a miss: Crossref files the standfirst of a
    news story in its abstract field, and that text confirms nothing (ADR-010).

    `skip` names the catalogue that discovered the candidate: it has already
    answered, and asking it again cannot change the answer.
    """
    key = bare_doi(doi)
    if not key:
        return Resolution()

    def fetch(url: str) -> dict[str, Any]:
        return get_json(url, user_agent=user_agent, timeout=timeout, delay=delay)

    for name, hop in CHAIN:
        if name == skip:
            continue
        try:
            text = hop(key, fetch)
        except (AttributeError, KeyError, TypeError, ValueError):
            # Valid JSON of an unexpected shape is an unreadable answer.
            continue
        if isinstance(text, str) and text_length(text) >= max(min_chars, 1):
            return Resolution(text=text, source=name)
    return Resolution()
