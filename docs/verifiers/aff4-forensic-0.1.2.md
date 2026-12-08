# Verifier: aff4-forensic 0.1.2

Research date: 2026-11-27. Direct test date: 2026-12-02. Status: confirmed by
direct test on Linux (`rust:1.87-bookworm` + `aff4-forensic-harness` 0.1.0
against real lab containers). Every statement below cites either the crate
source, the crates.io API, or the exact observed command and output.

## What it is

`aff4-forensic` is a Rust library on crates.io, "AFF4 forensic analyzer —
image-hash integrity verification and structural anomaly detection over the
aff4 reader" (crate description, `Cargo.toml` line 24). Author Albert Hui,
licence Apache-2.0, repository https://github.com/SecurityRonin/aff4-forensic
(`Cargo.toml` lines 17, 34, 35). The published crate was built from commit
`4976ebc3c596f3b91054f72fb3cd4231384b11d7`, directory `forensic`
(`.cargo_vcs_info.json`).

It is a library only. Its manifest declares a `[lib]` target and no `[[bin]]`
(`Cargo.toml` lines 37-39, `autobins = false` on line 20), and the crates.io
API lists `bin_names: []` for 0.1.2 (`GET https://crates.io/api/v1/crates/aff4-forensic`,
fetched 2026-11-27). The lab therefore runs it through
`tools/aff4-forensic-harness`.

The verification itself is done by its dependency `aff4` 0.2.6 (reader) and the
RustCrypto hash crates; `forensicnomicon` only supplies the report types.

## Obtaining the exact version

| Crate | Version | Published (crates.io) | SHA-256 of the `.crate` (matches the index `cksum`) |
| --- | --- | --- | --- |
| aff4-forensic | 0.1.2 | 2026-08-08T07:18:04Z | `598ddec28add74db640238e7606fd116cfa708e9710c287afbea6d5b2e37669f` |
| aff4 | 0.2.6 | 2026-08-08T07:17:54Z | `7396c40728940b651bfead87d6bfa7bf9a30a7a3ade83c1d1ec472346e70ead4` |

- Download: `https://crates.io/api/v1/crates/aff4-forensic/0.1.2/download` and
  `https://crates.io/api/v1/crates/aff4/0.2.6/download`. The digests above were
  computed with `sha256sum` on the downloaded files on 2026-11-27 and are equal
  to the `checksum` values crates.io returns for those versions.
- aff4-forensic 0.1.2 requires `aff4 = "0.2.6"` (`Cargo.toml` lines 45-46),
  i.e. `>=0.2.6, <0.3.0`. The newest 0.2.x on 2026-11-27 is 0.2.6 (0.3.0 exists
  but is outside the range), so 0.2.6 is the only version that can resolve.
- Out of scope: aff4-forensic 0.2.0 (published 2026-11-09).
- In the lab the crate is fetched by cargo when the harness is built; the
  harness `Cargo.toml` pins `aff4-forensic = "=0.1.2"` and its `Cargo.lock`
  pins every transitive crate with its registry checksum (see "Harness").

## How it verifies (source reading)

The only public verification entry point is

```rust
pub fn audit_image(path: &Path) -> Result<Vec<Finding>, Aff4Error>
```

(`aff4-forensic-0.1.2/src/lib.rs` line 95). Other public items are the
`Aff4Anomaly` enum (lines 28-40) and the re-exported report types `Finding` and
`Source` (line 21). `Aff4Error` comes from `aff4` and is not re-exported (line 14).

What `audit_image` does:

1. Opens the file with `aff4::Aff4Reader::open` (lib.rs line 96), which reads
   only the ZIP member `information.turtle` (aff4 `src/lib.rs` lines 147-155)
   and passes it to `parse_turtle` (aff4 `src/lib.rs` line 157).
2. `parse_turtle` (aff4 `src/meta.rs` lines 69-97) refuses an
   `aff4:EncryptedStream` (lines 77-83), uses an `aff4:Map` block if one exists
   (lines 86-88), otherwise needs a block containing `ImageStream`; without one
   it returns `Aff4Error::BadFormat("no aff4:ImageStream found in metadata")`
   (lines 90-94), displayed as `not a valid AFF4 image: no aff4:ImageStream
   found in metadata` (aff4 `src/error.rs` line 11).
3. Lists `aff4:UnreadableData` regions of a Map as `AFF4-HASH-UNREADABLE`
   findings (aff4-forensic lib.rs lines 125-127).
4. Takes the `aff4:hash` literals declared on the ImageStream block (aff4
   `src/meta.rs` lines 181-206, `Aff4Reader::stored_image_hashes`, aff4
   `src/lib.rs` lines 230-236), recomputes those it can over the decompressed
   ImageStream content (aff4-forensic lib.rs lines 129-143; aff4 `src/lib.rs`
   lines 260-279) and emits `AFF4-HASH-MISMATCH` for each difference (lines
   145-154). Supported algorithms: MD5, SHA1, SHA256, SHA512, BLAKE2B (lines
   174-183); any other algorithm is skipped silently (lines 113-115).
5. If no recognised hash is declared it returns the unreadable-region findings
   only, without reading any content (lines 135-137). An empty result therefore
   does not prove that any hash was compared.

The documented contract: "An empty result means every declared hash reconciled
and no region was unreadable" (lines 87-90); `Err` when "the image cannot be
opened or parsed" (lines 92-94). The crate defines no "valid/invalid" verdict
of its own; the harness maps this contract (empty = valid, any finding =
invalid, `Err` = error) and nothing else.

Files the code path never opens: `information.turtle.hashes`,
`information.turtle.2` or any `aff4l:imports` target, `information.turtle.sig`,
`information.turtle.cer`. A search of `aff4-0.2.6/src` and
`aff4-forensic-0.1.2/src` for `information.turtle`, `.hashes`, `turtle.sig`,
`turtle.cer`, `imports`, `x509` and `signature` finds ZIP lookups of
`information.turtle` only (aff4 `src/lib.rs` lines 79 and 151, `src/logical.rs`
line 85, `src/crypto.rs` line 55) and no other match in non-test code
(command: `grep -rn -E 'information\.turtle|\.hashes|turtle\.sig|turtle\.cer|imports|x509|signature|container\.hashes'`
over both `src` directories, 2026-11-27). `aff4`'s `crypto.rs` is AES-XTS
decryption of encrypted streams, not signature checking.

## Can it open AFF4-L logical containers with ZipSegment FileImages?

Not through `audit_image`. The lab's containers describe evidence as
`aff4:FileImage , aff4:Image , aff4:ZipSegment` nodes stored as ZIP members
named by their ARN, with no `aff4:ImageStream` and no `aff4:Map`. Step 2 above
then fails with `BadFormat`, so the expected harness result for every lab
container, including the unmutated baseline, is verdict `error`, exit code 3,
error `not a valid AFF4 image: no aff4:ImageStream found in metadata`. This is
a prediction from source; the harness test
`zip_segment_logical_container_is_refused_by_the_library` encodes it and will
confirm or refute it on the first `cargo test`.

The `aff4` 0.2.6 reader does contain an AFF4-L reader, `LogicalContainer`
(aff4 `src/logical.rs` lines 36-136), which lists `aff4:FileImage` nodes with
their `aff4:hash` values (aff4 `src/meta.rs` lines 248-273) and returns the
segment bytes, but it leaves hash comparison to the caller ("verify by
recomputing and comparing against `LogicalEntry::hashes`", logical.rs lines
125-126), reads only `information.turtle` (line 85), and aff4-forensic 0.1.2
never calls it. Using it from the harness would make the harness the verifier,
which the lab forbids, so the harness does not.

PRD F6 says the library "checks per-stream hashes only". Correction: it checks
only `aff4:ImageStream` content hashes (disk-image streams, or a FileImage
typed `aff4:ImageStream` under draft section 6.4). It does not check ZipSegment
FileImage hashes, and it cannot open a ZipSegment-only AFF4-L container at all.

## Invocation (automated, through the harness)

argv, as a list (no shell):

```
["/opt/coverage/verifiers/aff4-forensic-harness", "<absolute path of the mutated container>"]
```

On Windows, the binary is not built locally unless a Rust toolchain is
installed.

stdout carries exactly one JSON object on one line:

```json
{"harness_version": "0.1.0", "library": "aff4-forensic", "library_version": "0.1.2",
 "verdict": "valid" | "invalid" | "error",
 "checks": [{"name": "...", "outcome": "...", "detail": "..."}],
 "error": null | "..."}
```

| Exit | `verdict` | `checks` | `error` | Meaning |
| --- | --- | --- | --- | --- |
| 0 | `valid` | one entry `audit_image` / `completed` | null | `audit_image` returned `Ok([])` |
| 0 | `invalid` | `audit_image` / `completed`, then one entry per finding: `name` = finding code (`AFF4-HASH-MISMATCH`, `AFF4-HASH-UNREADABLE`, or a future code), `outcome` = `finding`, `detail` = `severity <SEV>: <note>` or `unrated: <note>` | null | `audit_image` returned at least one finding |
| 3 | `error` | `audit_image` / `error` (or `panic`), `detail` = error text | error text | `audit_image` returned `Err`, or panicked |
| 2 | `error` | empty | message | wrong argument count, or the path is missing, not a regular file or not readable; the library was not called |

stderr carries a usage line on exit code 2 and is otherwise empty unless the
library panics (Rust's default panic message).

Parsing rules for the adapter:

1. Timeout (60 s), a signal, or any exit code other than 0, 2, 3: Error.
2. stdout must parse as one JSON object with exactly the six keys above; else Error.
3. `library` must be `aff4-forensic` and `library_version` `0.1.2`; else Error
   (wrong binary installed).
4. Exit 0 with `verdict` `valid` maps to Valid (baseline) / Missed (mutation);
   exit 0 with `verdict` `invalid` maps to Invalid (baseline) / Detected
   (mutation). Exit 2 or 3 with `verdict` `error` maps to Error. Any other
   combination of exit code and verdict is an adapter Error.
5. Before mapping a mutation run to Detected or Missed, apply the capability
   table: every protection is `not_supported`, so every mutation of the lab's
   catalog resolves to Not supported (PRD section 5).
6. Store stdout, stderr and the exit code in the run manifest unchanged.

These rules are implemented in
`packages/core/src/coverage_core/adapters/aff4_forensic.py` (`interpret`). It
finds the harness through `COVERAGE_AFF4_FORENSIC_HARNESS`, else
`aff4-forensic-harness` on `PATH`, and writes the container into the run's
fresh directory as `container.aff4`. `coverage_core.process.run_process`
captures stdout and stderr as one stream. The harness writes nothing to stderr
when it exits 0, so on exit 0 the captured output must be exactly one line with
the object. On exit 2 or 3 the adapter reads the object on the last line only
for its error text, and the verdict is Error either way.

## Capability table

`packages/core/src/coverage_core/capabilities/aff4-forensic-0.1.2.toml`,
`mode = "automated"`, `confirmed = true` (confirmed 2026-12-02; see "Direct test
log").

| Protection | Value | Evidence |
| --- | --- | --- |
| `primary_hash.sha256` | not_supported | `information.turtle.hashes` is never opened (search above); `audit_image` reads only `information.turtle` (aff4 `src/lib.rs` 147-157) |
| `primary_hash.sha512` | not_supported | as above |
| `secondary_hash.sha256` | not_supported | no `aff4l:imports` handling anywhere; only `information.turtle` is parsed (aff4 `src/meta.rs` 69-97) |
| `secondary_hash.sha512` | not_supported | as above |
| `signature.cms` | not_supported | `.sig` / `.cer` never opened; no X.509 or CMS code in either crate (search above) |
| `signature.raw` | not_supported | as above |
| `stream_hash` | not_supported | only `aff4:ImageStream` content hashes are recomputed (aff4-forensic `src/lib.rs` 119-156); ZipSegment FileImage hashes are not, and a ZipSegment-only container is refused with `BadFormat` (aff4 `src/meta.rs` 90-94) |

## Harness

`tools/aff4-forensic-harness` (Rust, edition 2021, `rust-version = "1.87"`,
toolchain pinned to 1.87.0 in `rust-toolchain.toml`; aff4 0.2.6 uses
`usize::is_multiple_of`, stable since 1.87, `src/meta.rs` lines 353-357).

- Dependencies: `aff4-forensic = "=0.1.2"` and `serde_json = "=1.0.150"` only.
  The harness reads `Finding` fields through the re-export and renders
  `Severity` with its `Display` impl, so `forensicnomicon` and `aff4` need no
  direct dependency.
- `Cargo.lock` was derived without cargo on 2026-11-27: versions and checksums
  are those of aff4-forensic 0.1.2's own published `Cargo.lock`; dependency
  edges were recomputed from the crates.io sparse index under Cargo's lockfile
  rules. For every package both files contain, the dependency lists are
  identical except three edges that exist only through upstream dev-dependencies
  (`aff4 -> zip` via the `test-helpers` feature, `aff4-forensic -> tempfile`,
  `aff4-forensic -> zip`). All 59 registry crates declare a `rust_version` of
  at most 1.87 or none. If `cargo build --locked` rejects the file, run
  `cargo build` once without `--locked` and commit the rewritten lock.
- Build status: verified on 2026-12-02 in `rust:1.87-bookworm` (`rustc 1.87.0`):
  `cargo test --locked` passed 18/18 tests and `cargo build --locked --release`
  accepted `Cargo.lock` without modification.
- Tests: JSON mapping unit tests in `src/report.rs`; end-to-end tests in
  `src/main.rs` that run the real `audit_image` on synthetic ZIP fixtures built
  in the test (an ImageStream with a matching SHA-256, one with a wrong SHA-256,
  a non-ZIP file, a ZipSegment-only AFF4-L container), plus usage and I/O errors.

## Runs on the report dataset

The aff4-forensic runs on the report dataset (`docs/report/dataset/`, the same
48 mutated containers the reference verifier ran on) come from the workflow
`.github/workflows/aff4-forensic-dataset.yml`, started by hand
(`workflow_dispatch`) on `ubuntu-24.04`. It calls
`infra/ci/aff4-forensic-dataset.sh`: `verify` checks the reference container
digests and replays every stored recipe byte for byte; the harness is then
built and tested as in CI; `run` executes
`coverage-lab run --verifier aff4-forensic --recipes docs/report/dataset/mutated`,
which replays each stored recipe and refuses any container that is not
byte-identical to the stored one, so M8 and M9 use the dataset's own bytes
rather than a fresh chain. The artifact `aff4-forensic-dataset-results` (kept
90 days) holds `runs.json` and `runs.csv` from that one execution,
`matrix-<hash>-<form>.txt` for the four profiles, `SHA256SUMS` of the dataset
and `run-info.txt` (workflow run, commit, harness, rustc, runner OS, UTC date).

## Direct test log (2026-12-02)

1. **Harness build and unit/integration tests (`rust:1.87-bookworm`, Rust 1.87.0):**
   - Command: `cargo test --locked && cargo build --locked --release` in
     `tools/aff4-forensic-harness`.
   - Observed result: `Cargo.lock` accepted as-is; **18 passed; 0 failed**
     (including `zip_segment_logical_container_is_refused_by_the_library`,
     `image_stream_with_matching_hash_is_valid`, and
     `image_stream_with_wrong_hash_is_invalid_with_a_mismatch_finding`).
2. **Direct run on lab reference containers (`reference-cms.aff4l` and `reference-raw.aff4l`):**
   - Containers built with `coverage-lab build`:
     - CMS container SHA-256: `ed43f9453ff9fd789fe235f9922959851b3bffc39342e7782a73811da28f525c`
     - Raw container SHA-256: `864e56a65133e2028354ef94802ec5ee81268f1aed77c03c3cadd2dbb3cba5a6`
   - Command: `aff4-forensic-harness <container.aff4l>`
   - Observed result (identical for both CMS and Raw baselines):
     - Exit code: `3`
     - stdout:
       ```json
       {"checks":[{"detail":"not a valid AFF4 image: no aff4:ImageStream found in metadata","name":"audit_image","outcome":"error"}],"error":"not a valid AFF4 image: no aff4:ImageStream found in metadata","harness_version":"0.1.0","library":"aff4-forensic","library_version":"0.1.2","verdict":"error"}
       ```
3. **Full protocol matrix (`coverage-lab run` and `coverage-lab execute-plan`):**
   - Ran all 4 profiles (`SHA-256` and `SHA-512` × `cms` and `raw`) across
     `M1`–`M12` (48 `aff4-forensic` runs alongside 48 `reference` runs).
   - Every `M12` baseline ended with verdict `Error` (exit 3, message above),
     and every `M1`–`M11` mutation resolved to `Not supported` under the
     capability table (`0 / 0 detected (baseline not valid; not counted)`).
   - Executed `coverage-lab execute-plan` against the demonstration run set's
     import plan and imported all 48 verified manifests.

## Resolved questions (confirmed 2026-12-02)

1. Confirmed: on both CMS and Raw lab baseline containers, the harness exits `3`
   with verdict `error` and `not a valid AFF4 image: no aff4:ImageStream found
   in metadata`.
2. Decided (owner, 2026-11-27): aff4-forensic stays in the matrix, even though
   a baseline of Error makes the gate in `docs/adr/0002-baseline-verdict.md`
   block its other runs.
3. Confirmed: `Cargo.lock` is accepted unchanged by `cargo build --locked` and
   `cargo test --locked` on Rust 1.87.0.
