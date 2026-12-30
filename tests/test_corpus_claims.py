"""SC-2: a claim is verified against the paper's abstract or not at all."""

from __future__ import annotations


def test_verified_claims_rest_on_the_abstract(entry, analyse):
    for claim in analyse(entry).verified_claims:
        assert claim["checked_against"] == "abstract"


def test_nothing_is_verified_without_an_abstract(entry, analyse):
    analysis = analyse(entry)
    if not analysis.binding.get("abstract"):
        assert analysis.verified_claims == []


def test_the_corpus_exercises_verification(analyse):
    """Both rules above hold trivially if no claim is ever verified."""
    from conftest import CORPUS
    assert any(analyse(entry).verified_claims for entry in CORPUS)
