"""SC-1: no news item binds to itself, over a stored corpus of real items."""

from __future__ import annotations

import urllib.request

import pytest

from conftest import CORPUS
from sci.textutil import normalize

# The four items the first version bound to their own catalogue records and
# then approved, 4 out of 4.
FALSELY_BOUND = {
    "10.1126/science.z5r6v9y", "10.1126/science.zgjqlml",
    "10.1126/science.z6cupei", "10.1126/science.zyr86mi",
}


def test_the_corpus_is_large_enough_and_holds_the_four_known_cases():
    dois = {entry["item"]["doi"] for entry in CORPUS}
    assert len(dois) >= 20
    assert FALSELY_BOUND <= dois


def test_an_item_offered_its_own_record_refuses_it(entry, analyse):
    """Search returns a story's own record on some days only, so it is put in
    front of the binder here every time."""
    own = entry["own_record"]
    if own is None:
        assert entry["item"]["doi"] not in FALSELY_BOUND
        pytest.skip("OpenAlex holds no record of this item")
    found = entry["responses"]["openalex search"].get("results", [])
    others = [work for work in found if work["doi"] != own["doi"]]
    offered = {**entry, "responses": {**entry["responses"],
                                      "openalex search": {"results": [own, *others]}}}
    binding = analyse(offered).binding
    doi = entry["item"]["doi"]
    assert (binding["best"] or {}).get("doi") != doi
    assert "V1" in {r["rule"] for r in binding["rejected"] if r["doi"] == doi}


def test_no_item_binds_to_itself(entry, analyse, settings):
    binding = analyse(entry).binding
    if binding["status"] == "unbound":
        return
    best = binding["best"]
    assert best["doi"].lower() != entry["item"]["doi"].lower()
    editorial = settings.pipeline.get("binding", "editorial_venues")
    assert not any(normalize(name) in normalize(best["venue"]) for name in editorial)


def test_no_binding_offers_the_storys_own_standfirst_as_evidence(entry, analyse):
    """The print edition of a story has another DOI and a research venue."""
    binding = analyse(entry).binding
    standfirst = normalize(entry["item"]["summary"])
    if binding["status"] != "unbound" and standfirst:
        assert standfirst not in normalize(binding["abstract"])


@pytest.mark.parametrize("doi", sorted(FALSELY_BOUND))
def test_the_four_known_cases_are_unbound(doi, analyse):
    entry = next(e for e in CORPUS if e["item"]["doi"] == doi)
    assert analyse(entry).binding["status"] == "unbound"


def test_a_live_call_fails_the_test(no_network):
    with pytest.raises(AssertionError, match="live network call"):
        urllib.request.urlopen("https://api.openalex.org/works")
