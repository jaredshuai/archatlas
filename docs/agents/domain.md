# Domain Docs

Engineering skills consume domain documentation as follows.

## Before exploring

Read `GLOSSARY.md` at the repo root and any ADRs under `docs/adr/` that touch the area being changed. If either resource does not exist, proceed without creating it solely for setup.

## File structure

This is a single-context repo:

- `GLOSSARY.md` contains shared domain vocabulary.
- `docs/adr/` contains system-wide architecture decision records.
- `src/` contains implementation code when present.

## Vocabulary

When naming a domain concept in an issue, refactor proposal, hypothesis, or test, use the term defined in `GLOSSARY.md`. If the needed concept is missing, identify the terminology gap for domain modeling.

## ADR conflicts

If proposed work conflicts with an ADR, surface the conflict explicitly and identify the ADR before proceeding.
