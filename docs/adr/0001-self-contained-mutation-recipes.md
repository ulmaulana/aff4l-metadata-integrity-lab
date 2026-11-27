# ADR 0001: Self-contained mutation recipes

Status: accepted, 2026-11-27

## Context

PRD F10 requires that the same recipe on the same source always yields a
byte-identical mutated container. Two mutations need fresh cryptographic
material: M8 replaces the signature with one from another key, and M9 replaces
the certificate chain. Keys and RSA/ECDSA-with-random-nonce signatures are not
reproducible, so a recipe that only said "use another key" could not be
replayed.

## Decision

A mutation is split into two steps in `coverage_core.mutations`:

- `prepare(request, source)` validates the request against the source, fills
  documented defaults and generates any material the change needs. The result
  is a `Recipe`: mutation id, SHA-256 of the source container, and parameters.
  For M8 the parameters hold the replacement signature PEM and the other
  chain's public certificates; for M9 they hold the replacement chain. No
  private key is ever placed in a recipe.
- `apply(recipe, source)` is a pure function of the recipe and the source
  bytes: no clock, no randomness. It refuses a source whose digest differs
  from the recipe's.

Value edits record the field index and the expected current value, so a recipe
applied to a different source fails instead of editing the wrong literal.

Containers are written by a deterministic ZIP writer: fixed member order,
preserved per-member attributes, no extra fields, Stored members written
verbatim and Deflate members at level 6. M12 (baseline) passes the source
through the same writer and changes nothing else, so a verifier sees the same
archive layout in its baseline run as in its mutated runs. For containers made
by the builder (all members Stored) the baseline is byte-identical to the
source.

## Consequences

- Replay is exact and is tested for every mutation and every profile.
- A recipe is a JSON document (canonical form, sorted keys) whose SHA-256 is
  the recipe digest recorded in each run manifest.
- Recipes for M8 and M9 are a few kilobytes larger because they carry
  certificates.
- Mutating an uploaded container normalizes archive-level details that the
  writer does not preserve (extra fields, the exact compressed bytes of
  Deflate members); member contents outside the listed elements stay
  byte-identical.
