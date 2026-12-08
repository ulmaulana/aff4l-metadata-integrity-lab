# Third-party verifiers

One document per verifier version, each with the evidence behind that
version's capability table:

| Verifier | Version | Mode | Document | Capability table |
| --- | --- | --- | --- | --- |
| factum-rs | 2.6.0 | manual | [factum-rs-2.6.0.md](factum-rs-2.6.0.md) | `packages/core/src/coverage_core/capabilities/factum-rs-2.6.0.toml` |
| aff4-forensic | 0.1.2 | automated (through `tools/aff4-forensic-harness`) | [aff4-forensic-0.1.2.md](aff4-forensic-0.1.2.md) | `packages/core/src/coverage_core/capabilities/aff4-forensic-0.1.2.toml` |
| Gemino | 2.11.0 | manual | [gemino-2.11.0.md](gemino-2.11.0.md) | `packages/core/src/coverage_core/capabilities/gemino-2.11.0.toml` |
| factum-rs (library path) | 2.6.0 | automated (through `tools/factum-harness`) | [factum-rs-2.6.0.md](factum-rs-2.6.0.md#library-path-harness) | `packages/core/src/coverage_core/capabilities/factum-rs-library-2.6.0.toml` |
| Gemino (library path) | 2.11.0 | automated (through `tools/gemino-harness`) | [gemino-2.11.0.md](gemino-2.11.0.md#library-path-harness) | `packages/core/src/coverage_core/capabilities/gemino-library-2.11.0.toml` |

The two "library path" rows measure the routine a tool's GUI calls, not the GUI,
and are separate verifiers from the manual rows (ADR 0010).

Third-party verifiers are objects under test. They are never patched, forked
or wrapped in a way that changes their verdict (`CLAUDE.md`, domain rules).

## The capability-table rule (PRD section 5)

A run ends in exactly one result: Detected, Missed, Error or Not supported.
"Not supported" is decided by a documented capability table per verifier
version, not by guessing from the verifier's output. Coverage for a verifier is
detected divided by supported, shown as a fraction, never as a ranking.

Each table is a TOML file named `<verifier>-<version>.toml`:

```toml
verifier = "factum-rs"          # adapter key
display_name = "factum-rs"
version = "2.6.0"
mode = "manual"                 # "automated" or "manual"
confirmed = false
source = "docs/verifiers/factum-rs-2.6.0.md"

[protections]                   # each: "supported" | "not_supported" | "unknown"
"primary_hash.sha256" = "supported"
"primary_hash.sha512" = "supported"
"secondary_hash.sha256" = "supported"
"secondary_hash.sha512" = "supported"
"signature.cms" = "not_supported"
"signature.raw" = "not_supported"
"stream_hash" = "supported"
```

Rules for the values:

- A value other than `unknown` needs cited evidence in the verifier's
  document: a file and line in the verifier's source, a release-notes URL, or
  the exact command and output of a direct test.
- `primary_hash.*`: the verifier recomputes the digest of `information.turtle`
  and compares it with `information.turtle.hashes`, per algorithm.
- `secondary_hash.*`: the verifier recomputes the digest of each store linked
  with `aff4l:imports` and compares it with the value in the primary store.
- `signature.cms` / `signature.raw`: the verifier checks the signature in
  `information.turtle.sig`, in that form, and validates the chain in
  `information.turtle.cer`. If it does only one of the two, the value is
  `supported` and the document describes the gap.
- `stream_hash`: the verifier recomputes the linear `aff4:hash` of the
  evidence streams.
- `mode` is `automated` only when a headless verification path exists for that
  exact version, cited in the document; otherwise `manual`.
- Adding a verifier version means adding its own table and document
  (PRD section 12). A table is never edited to describe a different version.

## `confirmed`

`confirmed = false` means the table rests on source reading and documentation
only. It may be set to `true` only when a direct test of that exact version
has been recorded: the tool's version as it reports it, the container used,
the exact command or the manual steps, and the verifier's output (or a
screenshot for manual verifiers), for every row that is not `unknown`. Record
the test in the verifier's document with its date. As of 2026-11-27 no direct
test has been run for any third-party verifier. On 2026-12-02 aff4-forensic
0.1.2 was confirmed by direct test (`aff4-forensic-0.1.2.md`, "Direct test
log"; `confirmed = true`). The factum-rs and Gemino tables are unconfirmed.

## Importing recorded manual results

factum-rs and Gemino are graphical tools, so a full experiment would need one
web form per run. The CLI imports the observations instead, from a table with
one row per distinct container:

```
verifier,file,sha256,verdict_shown,message_shown,screenshot
```

- `verifier` is `factum` or `gemino`. `sha256` is the SHA-256 of the exact
  bytes the tool opened (a renamed copy keeps its digest). `verdict_shown` is
  the text the tool displayed, copied verbatim. `screenshot` is a PNG or JPEG
  (at most 5 MB) in the screenshot folder.
- Command (PowerShell):

  ```powershell
  uv run coverage-lab import-manual results.csv reference-cms.aff4l reference-raw.aff4l `
    --recipes stored --screenshots shots `
    --tool-version "factum=Factum 2.6.0" --tool-version "gemino=v2.11.0" `
    --output manual-runs.json --csv-output manual-runs.csv
  ```

  `--recipes` is the folder written by `run --out-dir`. Each recipe is replayed
  on its source and must reproduce its stored container byte for byte; the
  run's container digest is then looked up in the table, so one row fills every
  run with identical bytes (for example the SHA-256 and SHA-512 profiles of a
  mutation that does not touch the hash profile). The export has the format of
  `run`, so `coverage-lab matrix manual-runs.json` reads it.
- Verdict: the examiner's explicit `=> Valid`, `=> Invalid` or `=> Error` at the
  end of `message_shown` wins; otherwise the shown text is read by the rule in
  the adapter (`adapters/factum.py`: a cross mark is Invalid, a check mark or a
  warning sign alone is Valid, "Verification failed" is Error; `gemino`:
  `Done` is Valid, `Hash Verification Error` is Invalid, `Unable to Verify` is
  Error). Text that matches no rule, or that also carries another verdict's
  marker, is refused unless the note ends with an explicit verdict; it is never
  guessed. A note that contradicts the shown text is refused.
- The result is classified exactly as for the web form: the capability table of
  the tool version decides Not supported, otherwise Invalid is Detected, Valid
  is Missed and Error is Error. The tool version given must contain the
  adapter's version (2.6.0, 2.11.0), because the table describes that version.
- Every run stores `mode = manual`, `recorded_by = person`, the verbatim
  `verdict_shown` and note, the screenshot file name and `evidence_sha256`.
- Missing rows: every run needs a row, and the baseline (M12) rows are
  required. The one exception is a verifier whose baseline for that source and
  profile is not Valid (ADR 0002): its other runs without a row are not
  counted, are listed as "Not run" and are left out of the export. A row that
  matches no planned run is reported and ignored.
