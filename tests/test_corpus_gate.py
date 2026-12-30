"""SC-3: over real items the gate says both yes and no, and says why."""

from __future__ import annotations

from conftest import CORPUS

# How each of the gate's four conditions words a refusal.
CONDITIONS = ("no primary study bound", "hype score", "verified claim(s), need",
              "of checks could run")


def test_the_gate_discriminates(analyse):
    """0% is a failure on purpose: it means the thresholds let nothing through.
    Find out which threshold and why before touching this assertion."""
    passed = sum(analyse(entry).passes for entry in CORPUS)
    assert 0 < passed < len(CORPUS)


def test_every_blocked_item_names_a_condition(entry, analyse):
    analysis = analyse(entry)
    if analysis.passes:
        return
    blockers = analysis.gate["blockers"]
    assert blockers
    assert all(any(condition in b for condition in CONDITIONS) for b in blockers), blockers
