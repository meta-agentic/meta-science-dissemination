"""The abstract chain, and its place in binding (ADR-006, ADR-008).

A stub stands in for every catalogue at the HTTP boundary, so these tests run
the real URL building, response parsing and call accounting without a network.
"""

from __future__ import annotations

import io
import json
import urllib.error
import urllib.parse

import pytest

from sci import abstracts, bind
from sci.config import ConfigError, load, load_pipeline
from sci.store import Item

SETTINGS = load()
DOI = "10.1038/s41586-026-00001-0"
TITLE = "Comprehensive anatomical map of the human vagus nerve"
TEXT = (
    "We present a complete map of the human vagus nerve across four donors. "
    "Serial sections were imaged at micrometre resolution and every fascicle was "
    "traced from the brainstem to the abdomen. Branching differed between donors, "
    "while the order in which organs were reached did not."
)
STANDFIRST = "Four donors yield a complete map of the vagus nerve"
HOSTS = {
    "api.openalex.org": "openalex",
    "api.crossref.org": "crossref",
    "www.ebi.ac.uk": "europepmc",
    "api.semanticscholar.org": "semanticscholar",
}
ANSWERS = {
    "openalex": {"abstract_inverted_index": {w: [i] for i, w in enumerate([f"word{n}" for n in range(60)])}},
    "crossref": {"message": {"abstract": f"<jats:p>{TEXT}</jats:p>"}},
    "europepmc": {"resultList": {"result": [{"doi": DOI.upper(), "abstractText": TEXT}]}},
    "semanticscholar": {"abstract": TEXT},
}


class Response(io.BytesIO):
    def __init__(self, body: bytes, status: int = 200) -> None:
        super().__init__(body)
        self.status = status


class Network:
    """Answers per catalogue; everything not configured is an empty object."""

    def __init__(self) -> None:
        self.works: list[dict] = []
        self.crossref_works: list[dict] = []
        self.lookups: dict[str, object] = {}
        self.calls: list[tuple[str, str]] = []

    def urlopen(self, request, timeout=None):
        url = urllib.parse.urlsplit(request.full_url)
        name = HOSTS[url.netloc]
        if name == "openalex" and "search=" in url.query:
            return Response(json.dumps({"results": self.works}).encode())
        if name == "crossref" and "query.bibliographic=" in url.query:
            return Response(json.dumps({"message": {"items": self.crossref_works}}).encode())
        self.calls.append((name, urllib.parse.unquote(request.full_url)))
        answer = self.lookups.get(name, {})
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, Response):
            return answer
        return Response(json.dumps(answer).encode())

    @property
    def asked(self) -> list[str]:
        return [name for name, _ in self.calls]


@pytest.fixture
def network(monkeypatch):
    stub = Network()
    monkeypatch.setattr("urllib.request.urlopen", stub.urlopen)
    monkeypatch.setattr(abstracts.time, "sleep", lambda _: None)
    monkeypatch.setattr(abstracts, "_last_call", {})
    return stub


def resolve(doi: str | None = DOI, skip: str = "") -> abstracts.Resolution:
    return abstracts.resolve(doi, skip=skip, min_chars=200, user_agent="test", timeout=1, delay=0)


def news_item() -> Item:
    return Item(
        id="science_news:test", source_id="science_news",
        title="Human vagus nerve gets a comprehensive anatomical map",
        summary=STANDFIRST,
        link="https://example.org/a", doi="10.1126/science.z5r6v9y",
        published_at="2026-08-03T12:40:00+00:00",
    )


def work(doi: str | None = DOI, title: str = TITLE, **kw) -> dict:
    return {"doi": f"https://doi.org/{doi}" if doi else None, "title": title,
            "publication_date": "2026-08-01", "type": "article",
            "primary_location": {"source": {"display_name": "Nature"}}, **kw}


class TestChain:
    @pytest.mark.parametrize("name", list(ANSWERS))
    def test_each_catalogue_can_supply_the_abstract(self, network, name):
        network.lookups = {name: ANSWERS[name]}
        found = resolve()
        assert found.source == name
        assert abstracts.text_length(found.text) >= 200

    def test_the_first_non_empty_answer_stops_the_walk(self, network):
        network.lookups = ANSWERS
        resolve(skip="openalex")
        assert network.asked == ["crossref"]

    def test_order_with_every_catalogue_missing(self, network):
        assert resolve() == abstracts.Resolution()
        assert network.asked == ["openalex", "crossref", "europepmc", "semanticscholar"]

    @pytest.mark.parametrize("failure", [
        TimeoutError("slow"),
        ConnectionResetError("dropped"),
        urllib.error.HTTPError("u", 503, "down", {}, None),
        Response(b"{}", status=202),
        Response(b"<html>not json"),
        Response(b"\xff\xfe"),
        ["a", "list"],
        {"message": "a string where an object belongs"},
        {"message": {"abstract": "<jats:p> </jats:p>"}},
        {"message": {"abstract": f"<jats:p>{STANDFIRST}</jats:p>"}},
    ], ids=lambda f: type(f).__name__)
    def test_a_failed_hop_is_a_miss_and_is_not_retried(self, network, failure):
        network.lookups = {"crossref": failure, "europepmc": ANSWERS["europepmc"]}
        assert resolve(skip="openalex").source == "europepmc"
        assert network.asked == ["crossref", "europepmc"]

    def test_a_search_hit_for_another_doi_is_not_accepted(self, network):
        network.lookups = {"europepmc": {"resultList": {"result": [
            {"doi": "10.1/other", "abstractText": "Another paper."}]}}}
        assert resolve().text == ""

    def test_a_doi_with_reserved_characters_is_quoted(self, network):
        network.lookups = {"crossref": ANSWERS["crossref"]}
        doi = "10.1002/(SICI)1097-0258(19980815)17:15<1661::AID>3.0.CO;2-2"
        assert resolve(doi).source == "crossref"
        assert all(doi in url for _, url in network.calls)

    @pytest.mark.parametrize("doi", [None, "", "  "])
    def test_without_a_doi_nothing_is_asked(self, network, doi):
        assert resolve(doi).text == ""
        assert network.calls == []

    def test_calls_to_one_host_are_spaced(self, monkeypatch):
        slept: list[float] = []
        monkeypatch.setattr(abstracts, "_last_call", {})
        monkeypatch.setattr(abstracts.time, "monotonic", lambda: 100.0)
        monkeypatch.setattr(abstracts.time, "sleep", slept.append)
        for host in ("a", "b", "a"):
            abstracts._wait_for(host, 1.0)
        assert slept == [1.0]


class TestPlacementInBinding:
    def test_an_abstract_held_only_by_europe_pmc_binds_the_item(self, network):
        network.works = [work()]
        network.lookups = {"europepmc": ANSWERS["europepmc"]}
        ledger = bind.bind_item(news_item(), SETTINGS).to_dict()
        assert ledger["status"] == "bound"
        assert ledger["abstract"] == TEXT
        assert ledger["best"]["components"]["abstract"] > 0

    def test_ledger_separates_the_finder_from_the_supplier(self, network):
        network.works = [work()]
        network.lookups = {"europepmc": ANSWERS["europepmc"]}
        ledger = bind.bind_item(news_item(), SETTINGS).to_dict()
        assert ledger["best"]["catalogue"] == "openalex"
        assert ledger["abstract_source"] == "europepmc"

    def test_the_print_edition_of_the_story_does_not_bind(self, network):
        """Found live: a research-shaped DOI whose "abstract" is the item's own
        standfirst. Every other rule passes it, and it scores as `bound`."""
        network.works = [work(doi="10.1126/science.aem2419", title=news_item().title,
                              primary_location={"source": {"display_name": "Science"}})]
        network.lookups = {"crossref": {"message": {
            "abstract": f"<jats:p>{STANDFIRST}</jats:p>"}}}
        binding = bind.bind_item(news_item(), SETTINGS)
        assert binding.status == "unbound"
        assert [r.rule for r in binding.rejected] == ["V5"]

    def test_a_standfirst_from_discovery_is_replaced_by_the_real_abstract(self, network):
        network.crossref_works = [{"DOI": DOI, "title": [TITLE], "type": "journal-article",
                                   "abstract": STANDFIRST,
                                   "issued": {"date-parts": [[2026, 8, 1]]}}]
        network.lookups = {"europepmc": ANSWERS["europepmc"]}
        ledger = bind.bind_item(news_item(), SETTINGS).to_dict()
        assert (ledger["abstract"], ledger["abstract_source"]) == (TEXT, "europepmc")

    def test_an_abstract_from_discovery_costs_no_call(self, network):
        index: dict[str, list[int]] = {}
        for position, word in enumerate(TEXT.split()):
            index.setdefault(word, []).append(position)
        network.works = [work(abstract_inverted_index=index)]
        ledger = bind.bind_item(news_item(), SETTINGS).to_dict()
        assert ledger["abstract_source"] == "openalex"
        assert network.calls == []

    def test_the_discovering_catalogue_is_not_asked_again(self, network):
        network.crossref_works = [{"DOI": DOI, "title": [TITLE], "type": "journal-article",
                                   "issued": {"date-parts": [[2026, 8, 1]]}}]
        bind.bind_item(news_item(), SETTINGS)
        assert network.asked == ["openalex", "europepmc", "semanticscholar"]

    def test_calls_are_bounded_when_every_catalogue_misses(self, network):
        network.works = [work(doi=f"10.1/{n}") for n in range(25)]
        binding = bind.bind_item(news_item(), SETTINGS)
        top_n = SETTINGS.pipeline.get("binding", "resolve_top_n")
        assert len(network.calls) == top_n * 3
        assert binding.status == "unbound"
        assert f"{25 - top_n} candidate(s) without an abstract" in binding.reason

    def test_the_best_ranked_candidates_are_the_ones_looked_up(self, network):
        network.works = [work(doi=f"10.1/{n}", title="Unrelated soil chemistry")
                         for n in range(10)] + [work()]
        network.lookups = {"europepmc": ANSWERS["europepmc"]}
        assert bind.bind_item(news_item(), SETTINGS).status == "bound"

    @pytest.mark.parametrize("dead", [
        work(doi=None),
        work(doi="10.1126/science.z5r6v9y"),
        work(doi="10.1126/science.zgjqlml"),
        work(type="editorial"),
        work(primary_location={"source": {"display_name": "AAAS Articles DO Group"}}),
    ], ids=["no-doi", "V1", "V3", "V4", "V2"])
    def test_a_candidate_no_catalogue_could_rescue_is_not_looked_up(self, network, dead):
        network.works = [dead]
        network.lookups = ANSWERS
        assert bind.bind_item(news_item(), SETTINGS).status == "unbound"
        assert network.calls == []


@pytest.mark.parametrize("value", ["0", "-1", "2.5", "true", "many"])
@pytest.mark.parametrize("key, shipped", [("resolve_top_n", 5), ("min_abstract_chars", 200)])
def test_resolution_limits_must_be_positive_integers(tmp_path, key, shipped, value):
    source = (SETTINGS.root / "config" / "pipeline.yaml").read_text(encoding="utf-8")
    path = tmp_path / "pipeline.yaml"
    path.write_text(source.replace(f"{key}: {shipped}", f"{key}: {value}"),
                    encoding="utf-8")
    with pytest.raises(ConfigError, match=key):
        load_pipeline(path)
