# ADR-010 — Text shorter than a real abstract is not an abstract

Date: 2026-12-30
Status: proposed
Amends: ADR-008 (validity rule V5, which asked only whether the abstract was blank)

## Context

V5 discards a candidate with no abstract. Until the resolution chain existed, that rule also caught something it was never written for: the print edition of a news story.

Science publishes a story online under a news-shaped DOI, then prints it in the journal under a research-shaped one. The printed page is indexed as `journal-article`, in the venue `Science`, so it passes V1 to V4. OpenAlex holds no abstract for it, so V5 rejected it. Crossref does hold one: the story's standfirst.

The first live run of the chain found the consequence. The news item `10.1126/science.z3nt95v` came out `bound` to `10.1126/science.aem2419`, its own print edition, by the same reporter. The text supplied as the abstract was, word for word, the standfirst of the news item. Its claims would have been verified against the text they were extracted from, which is the failure INV-1 exists to prevent.

## The measurement

Crossref, 2026-12-30, characters of text in the abstract field once markup is removed:

| Sample | up to 151 | 152 to 400 | over 400 |
|---|---|---|---|
| Science, 200 records since 2026-06-01 | 99 | 0 | 101 |
| Nature, 200 records since 2026-06-01 | 0 | 0 | 200 |
| Any journal, 100 at random since 2025 | 1 | 2 | 97 |

## Decision

V5 also rejects a candidate whose abstract is shorter than `binding.min_abstract_chars`, set to 200. The resolution chain applies the same minimum, so a standfirst from one catalogue does not stop the walk before another catalogue can supply the real abstract. The rejection reason states the length found.

## Alternatives rejected

- **Compare the abstract with the item's own standfirst.** It catches the case above and misses its neighbour: in the same run `10.1126/science.aem2421`, also a print edition, carried a reworded standfirst.
- **Require references.** Of the 99 short Science records, 31 list at least one reference, and in the random sample 56 of 96 full-length records list none.
- **Extend the DOI patterns of V3.** The printed page's DOI has the same shape as a research paper's.

## Consequences

Genuine papers with a very short abstract can no longer bind. The random sample suggests about 2 in 100, and an unbound item goes to review rather than being lost. Abstracts in a script that needs fewer characters, such as Chinese, are over-represented among them.

The length is a proxy. A news page with a long summary would still pass, so this narrows the gap rather than closing it by construction.

## What would reopen this

A binding to journalism with more than 200 characters in its abstract field, or a real study rejected by this rule.
