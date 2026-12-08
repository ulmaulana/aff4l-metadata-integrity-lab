# ADR 0009: Ablation configurations and repeatability

Status: accepted by the project owner, 2026-12-08

## Context

The research plan (`docs/research gap.md` sections 5 to 7) asks for an ablation
study (R5): remove one protection at a time from the reference container and
repeat the whole mutation catalog. Some mutations then target an element the
configuration does not contain, for example M5, M6 and M10 without a hash file,
M3 and M4 without a secondary store, M7 to M9 without a signature. PRD section 5
allows exactly four results (`detected`, `missed`, `error`, `not_supported`)
and CLAUDE.md forbids inferring one. The plan also asks for each run to be
repeated three times (R6).

## Decision

- A mutation whose element is absent is **not applicable**. It is not run, no
  result is recorded for it and no fifth result value exists. The mutation lab
  already decides applicability: `prepare` raises `MutationNotApplicable` when
  the element is missing (M2 additionally needs a signature, because only the
  signature covers it; M5 needs the profile's own digest; M10 needs both
  digests). The ablation reuses that rule unchanged.
- The ablation export lists every not-applicable cell with the mutation lab's
  reason (`not_applicable` in the JSON, status `not_applicable` in the CSV) and
  the Markdown table shows `n/a`. These cells are excluded from every fraction.
- Applicable mutations run exactly as in the main study. The verifier's output
  is recorded as it is, including under a configuration where the verifier's
  required protection is missing. The baseline gate of ADR 0002 applies
  unchanged: for a configuration whose unmutated container the verifier reports
  as invalid (for example A2 under the reference verifier, which requires the
  profile's digest), the cells are shown but the fraction reads "not counted
  (baseline invalid)".
- Configurations A0 to A6 are built by the builder (`--config`, or
  `coverage_core.ablation.CONFIGS`). "No hash file" leaves out
  `information.turtle.hashes`. The digests of evidence members and of the
  secondary store stay recorded in every configuration: ablation removes
  protections of the metadata, not the file digests. Each configuration is
  built for each signature form; an unsigned configuration is the same bytes
  under both forms, and the form is only the view the run is classified under.
- Every manifest of an ablation run set is exported with its configuration
  next to it (`runs[].configuration`); the manifest schema is unchanged.
- Repeats run on stored bytes: `repeat` replays the stored recipes (the
  `--recipes` path) and `ablation --repeats` reuses the same mutated bytes.
  Agreement is computed per cell from the stored exports. A cell agrees when
  every repeat has the same result (the baseline verdict for M12); a cell
  missing from a repeat is a disagreement and is never filled in. Verdict and
  container-digest agreement are reported next to it.

## Consequences

- Fractions in the ablation table are comparable only among cells that
  applied; the number of n/a cells is in the JSON summaries.
- The ablation says which protection is responsible for a detection only for
  verifiers whose baseline is valid in that configuration.
- No schema, migration or API change.
