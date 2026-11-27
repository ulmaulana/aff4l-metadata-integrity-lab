# ADR 0002: Baseline runs record a verdict, not a result

Status: accepted by the project owner, 2026-11-27

## Context

PRD section 5 defines four results. "Missed" means the verifier reported the
container as valid although it was mutated. The baseline mutation M12 does not
change the container, so for M12 "Missed" would describe the healthy case and
the screen would show the signal color where nothing is wrong. The PRD also
says that the unmutated container must be reported valid before a verifier's
other runs count.

## Decision

- A run of M12 stores `baseline_verdict` (`valid`, `invalid` or `error`) and no
  result. Every other run stores exactly one of the four results.
- The baseline row of the coverage matrix shows Valid, Invalid or Error.
  Invalid uses the signal color, because it marks a verifier that flagged an
  unchanged container.
- M12 is excluded from the "detected / supported" fraction.
- A verifier's fraction for a profile counts only when its latest baseline run
  for that profile is Valid (`coverage_core.coverage.build_matrix`).

## Consequences

- This is the one documented exception to "every run ends in exactly one
  result" (PRD section 5, CLAUDE.md domain rules).
- Exports carry both a `result` and a `baseline_verdict` column; exactly one
  of them is set for any run.
