"""Capture the regression corpus from live feeds and catalogues. Run by hand.

    .venv/bin/python scripts/capture_fixtures.py            # re-capture the stored items
    .venv/bin/python scripts/capture_fixtures.py --feed     # and add today's news items
    .venv/bin/python scripts/capture_fixtures.py --db data/sci.db   # and add stored news items

It calls the catalogues and the `claude` CLI once per item, and is never
invoked by the tests. Review the diff before committing: a changed verdict may
be a change in a catalogue or a change in the code.

This repository is public, so an abstract is kept as prose only where OpenAlex
supplied it (CC0). Abstracts from the other catalogues are kept as an
alphabetical list of their words. Term overlap and number checks read the same
from either form; a rule that looks for a phrase cannot match in a word list.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from dataclasses import asdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]

from corpus import FIXTURES, load_corpus, response_key  # noqa: E402
from sci import abstracts  # noqa: E402
from sci.config import Settings, load  # noqa: E402
from sci.fetch import fetch_source  # noqa: E402
from sci.llm import LLM, from_settings  # noqa: E402
from sci.pipeline import analyse_item  # noqa: E402
from sci.store import Item, Store, utcnow  # noqa: E402
from sci.textutil import strip_html  # noqa: E402


def _storable(text: str | None, minimum: int) -> str | None:
    """A word list in place of an abstract. A standfirst is kept as it is: it
    is one line, and it is the evidence the length rule is tested on."""
    if abstracts.text_length(text) < minimum:
        return text
    return " ".join(sorted(strip_html(text or "").split(), key=str.lower))


def _trim(key: str, payload: dict[str, Any], minimum: int) -> dict[str, Any]:
    """Only the fields the pipeline reads, in the catalogue's own shape."""
    catalogue, _, subject = key.partition(" ")
    if not payload:
        return {}
    if key == "openalex search":
        return {"results": [
            {**work, "primary_location": {"source": {"display_name": (
                ((work.get("primary_location") or {}).get("source") or {}).get("display_name"))}}}
            for work in payload.get("results") or []]}
    if catalogue == "openalex":
        return {"abstract_inverted_index": payload.get("abstract_inverted_index")}
    if key == "crossref search":
        items = (payload.get("message") or {}).get("items") or []
        return {"message": {"items": [
            {**work, "abstract": _storable(work.get("abstract"), minimum)} for work in items]}}
    if catalogue == "crossref":
        text = (payload.get("message") or {}).get("abstract")
        return {"message": {"abstract": _storable(text, minimum)}}
    if catalogue == "europepmc":
        results = (payload.get("resultList") or {}).get("result") or []
        return {"resultList": {"result": [
            {"doi": r.get("doi"), "abstractText": _storable(r.get("abstractText"), minimum)}
            for r in results]}}
    return {"abstract": _storable(payload.get("abstract"), minimum)}


def own_record(item: Item, settings: Settings) -> dict[str, Any] | None:
    """The news item's own OpenAlex record, asked for by DOI.

    Search returns it on some days and not on others. The binder has to refuse
    it whenever it appears, so the tests offer it every time.
    """
    work = abstracts.get_json(
        f"{abstracts.OPENALEX}/doi:{item.doi}?select=doi,title,abstract_inverted_index,"
        "publication_date,type,primary_location",
        user_agent=str(settings.pipeline.get("fetch", "user_agent")),
        timeout=int(settings.pipeline.get("fetch", "timeout_seconds")),
        delay=float(settings.pipeline.get("fetch", "delay_seconds")))
    return _trim("openalex search", {"results": [work]}, 0)["results"][0] if work else None


def capture(item: Item, store: Store, settings: Settings, llm: LLM) -> dict[str, Any]:
    minimum = int(settings.pipeline.get("binding", "min_abstract_chars"))
    responses: dict[str, Any] = {}
    proposals: list[Any] = []
    live_get, live_complete = abstracts.get_json, llm.complete_json

    def get_json(url: str, **kw: Any) -> dict[str, Any]:
        payload = live_get(url, **kw)
        responses[response_key(url)] = _trim(response_key(url), payload, minimum)
        return payload

    def complete_json(prompt: str, **kw: Any) -> Any:
        proposals.append(live_complete(prompt, **kw))
        return proposals[-1]

    abstracts.get_json = get_json
    llm.complete_json = complete_json  # type: ignore[method-assign]
    try:
        analysis = analyse_item(item, store, settings, llm)
    finally:
        abstracts.get_json = live_get
        llm.complete_json = live_complete  # type: ignore[method-assign]

    if not proposals or not isinstance(proposals[0], list):
        raise SystemExit(f"{item.doi}: the model proposed no claims; nothing was written")
    print(f"{analysis.gate['binding_status']:<8} "
          f"{'PASS' if analysis.passes else 'review':<7} {item.title[:70]}")
    return {
        "captured_at": utcnow(),
        "item": {k: v for k, v in asdict(item).items() if k != "raw"},
        # The quoted evidence is dropped: it is publisher prose, and the
        # verifier does not read it.
        "proposals": [{k: v for k, v in claim.items() if k != "evidence"}
                      for claim in proposals[0] if isinstance(claim, dict)],
        "own_record": own_record(item, settings) if item.doi else None,
        "responses": responses,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--feed", action="store_true", help="add the items in the live primary feeds")
    parser.add_argument("--db", type=Path, help="add the primary items of a pipeline database")
    args = parser.parse_args()
    if args.db and not args.db.is_file():
        parser.error(f"no such database: {args.db}")

    settings = load()
    llm = from_settings(settings)
    items = {entry["item"]["id"]: Item(**entry["item"]) for entry in load_corpus()}
    with tempfile.TemporaryDirectory() as tmp, Store(Path(tmp) / "capture.db") as store:
        for source in settings.sources.primary:
            if args.feed:
                fetch_source(source, store, settings)
            for item in store.items(source_id=source.id):
                items.setdefault(item.id, item)
            if args.db:
                with Store(args.db) as other:
                    for item in other.items(source_id=source.id):
                        items.setdefault(item.id, item)

    # Corroboration is out of scope for the corpus, so it runs over no feeds.
    with tempfile.TemporaryDirectory() as tmp, Store(Path(tmp) / "empty.db") as store:
        for item in items.values():
            entry = capture(item, store, settings, llm)
            name = (item.doi or item.id).rsplit(".", 1)[-1].replace(":", "-").replace("/", "-")
            (FIXTURES / f"{name}.json").write_text(
                json.dumps(entry, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
