# Third-party verifiers

One document per verifier version, each with the evidence behind that
version's capability table:

| Verifier | Version | Mode | Document | Capability table |
| --- | --- | --- | --- | --- |
| factum-rs | 2.6.0 | manual | [factum-rs-2.6.0.md](factum-rs-2.6.0.md) | `packages/core/src/coverage_core/capabilities/factum-rs-2.6.0.toml` |
| aff4-forensic | 0.1.2 | automated (through `tools/aff4-forensic-harness`) | [aff4-forensic-0.1.2.md](aff4-forensic-0.1.2.md) | `packages/core/src/coverage_core/capabilities/aff4-forensic-0.1.2.toml` |
| Gemino | 2.11.0 | manual | [gemino-2.11.0.md](gemino-2.11.0.md) | `packages/core/src/coverage_core/capabilities/gemino-2.11.0.toml` |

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
