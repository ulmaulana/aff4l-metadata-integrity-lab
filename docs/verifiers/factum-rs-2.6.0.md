# Verifier: factum-rs 2.6.0

Research date: 2026-11-27. Status: from source, direct test pending. No factum
binary and no factum script has been run on this machine; every statement cites
the 2.6.0 source, the GitHub API or the command that produced it. Paths below
are relative to `factum-2.6.0-vendored-source/` unless stated.

## What it is

factum is a forensic note-taking tool with GPG-signed, tamper-evident case logs
(`Cargo.toml` line 6), GUI and CLI in one binary (`Cargo.toml` lines 19-26),
BSD-3-Clause, by Mario Stöckl, https://github.com/overcuriousity/factum-rs.
Release 2.6.0 (PR #21 "Release 2.6.0: evidence containers (AFF4-L v1.0,
signed, verified)", merge commit `2ca30b9f3b10b0fe1effe18ff87a7a06de06ddea`,
published 2026-10-28T11:10:25Z) added evidence containers: factum writes
AFF4-L v1.0 containers and verifies them with "Verify Container…"
(`CHANGELOG.md` lines 8-26).

## Obtaining the exact version

Release page: https://github.com/overcuriousity/factum-rs/releases/tag/v2.6.0.
Asset digests as reported by `GET https://api.github.com/repos/overcuriousity/factum-rs/releases/tags/v2.6.0`
(2026-11-27); they equal the lines of the release's `SHA256SUMS`:

| Asset | SHA-256 |
| --- | --- |
| `factum-x86_64-pc-windows-msvc.zip` (GUI + CLI) | `9c670a5a12f20df47dc991133318d6c592cfe46171382957c1384893184d24bd` |
| `factum-aarch64-apple-darwin.tar.gz` | `b9360bbc27bac80d77acd96617a1bc1ce91c4ce9343c47bee56010ec826c4362` |
| `factum-x86_64-apple-darwin.tar.gz` | `5c2b2172bb599eba58d054d5443c0278f986474a12dc52abce66edc988609210` |
| `factum-x86_64-unknown-linux-gnu.tar.gz` | `ac49ae75f1f38de88f289aeccec13751decd78765173e4934b5897f8ddd7cb2e` |
| `factum-aarch64-unknown-linux-gnu.tar.gz` | `d99b03a8fdf00ca8b3141c4946eb991ba0575a596440aa973ccd5aaa09b1f219` |
| `factum-cli-x86_64-unknown-linux-musl.tar.gz` (no GUI) | `777ce77270f74a06576e66c89b5678015d7eecd35d02bdd8c0d4fe639bc048cb` |
| `factum-2.6.0-vendored-source.tar.gz` | `d09c534a084501a118d1dfe328d1e6e6de8b53e327750e64cd09bb2acd21a32b` |
| `SHA256SUMS` | `2152bb727d6e3449015c788c4ea1ecfa69832e5e0d2101aa96bc7405e7e685d3` |

The source tarball and `SHA256SUMS` were downloaded on 2026-11-27 and checked
with `sha256sum`; both match. The binaries were not downloaded. The release has
no `SHA256SUMS.asc` (the workflow adds one only when a signing secret is set,
`.github/workflows/release.yml` line 7); the README names
`gh attestation verify <asset> --repo overcuriousity/factum-rs` for build
provenance (`README.md` line 58).

## Headless path: none in the factum binary

The factum binary cannot verify a container without its GUI.

- The CLI is the clap struct `Args` (`src/cli.rs` lines 19-81). Its only
  verification flag is `--verify [CASE]`, which verifies a case log
  (`src/cli.rs` lines 57-59 and 333-338: `factum.verify_case(...)`, exit code 1
  when the case fails). No flag takes a container path.
- `main` runs either the GUI (`--gui`) or `cli::run` (`src/main.rs` lines 22-29).
- Container verification is `Factum::verify_container_file`
  (`src/containers.rs` line 1035), which calls
  `container::verify::verify_file` (`src/container/verify.rs` line 515). Its
  only caller outside tests is the GUI worker (`src/gui/workers.rs` line 200);
  search: `grep -rn 'verify_container_file\|verify_file(' src tests examples`.
- The `factum-cli-x86_64-unknown-linux-musl` asset is the same binary built with
  `--no-default-features` (`release.yml` line 85), i.e. the same CLI without the
  GUI, so it has no container verification either.

`mode = "manual"`. The examiner uses the GUI (protocol below).

### The separate script `verify_container.py`

factum 2.6.0 also ships a stand-alone Python verifier,
`src/container/verify_container.py`, embedded into every container factum
writes (`src/container/volume.rs` lines 29 and 531) and documented in
`README.md` lines 158-160. It is headless:

```
python3 verify_container.py <container> [--ca ROOT.pem] [--use-carried-key]
```

It prints one line per check prefixed `✓`, `⚠` or `✗`, ends with
`Result: OK|FAIL — <n> failure(s), <m> warning(s)` and exits 0 only if nothing
failed, 1 otherwise (`verify_container.py` lines 9, 50-61, 557-558); argparse
usage errors exit 2 (Python's argparse default). There is no machine-readable
output. It is a different implementation from the GUI verifier, written "for an
evidence container written by factum" (lines 2, 462), and it would not handle
the lab's containers:

- Its Turtle reader accepts only factum's own line layout and raises
  `not factum's Turtle layout` otherwise (lines 64-122). The lab's hash file
  starts `@prefix aff4:  <...> .` (two spaces), which the `PREFIX` pattern on
  line 66 does not match, so `information.turtle.hashes cannot be read` would
  fail (lines 440-444).
- No `aff4l:imports` handling (the word does not occur in the file), so no
  secondary-store check.
- Signatures only from `information.turtle.factum.sig/.cer` (lines 35-36,
  517-520), verified with `openssl cms -verify` against `--ca` or, without it,
  against the root the container itself carries (lines 409-413, 420-424).
- Stream hashes MD5, SHA-1, SHA-256 (line 229), segments looked up under
  URL-encoded ARNs (lines 170-177).

Whether this script should become a second, automated factum verifier with its
own capability table is an owner decision (open question 2). It is not counted
in `factum-rs-2.6.0.toml`.

## What "Verify Container…" checks (source reading)

`verify_file` (`src/container/verify.rs` lines 515-939); the overall verdict is
the worst finding level, OK < WARN < FAIL (`ContainerReport::overall`, lines
81-84; `worst`, `src/verifier.rs` lines 101-103).

1. Format gate: `version.txt` must give `major=2` and `minor=1`, else a WARN
   `unsupported` "nothing was checked" (lines 566-594). A `tool=` starting with
   `factum` marks a factum container; otherwise "written by another tool"
   (lines 595-599). The lab writes `major=2`, `minor=1`.
2. Volume: the UUID comes from `container.description` (lines 619-626).
3. Primary hash: `information.turtle` against `information.turtle.hashes`
   (`check_turtle_hashes`, lines 129-162). Missing hash file: FAIL (131-133).
   Every triple whose literal is typed `…#SHA256` or `…#SHA512` is recomputed and
   compared, a mismatch is FAIL (140-154); none of the two present is FAIL
   (156-160). The subject of the triple is not checked, and other algorithms are
   ignored.
4. Secondary stores: `resolve_imports` (lines 449-499) follows
   `<aff4://<uuid>> aff4l:imports <store>`, reads the member, FAILs if it is
   missing (466-469) or the primary store gives no SHA-512/SHA-256 for it
   (471-477), FAILs on a mismatch (478-486), then merges its triples into the
   graph (487-495). The `aff4l` namespace is matched with both `https://` and
   `http://` spellings (`src/container/turtle.rs` lines 69-81), so the lab's
   `http://aff4.org/Schema/2022/#` prefix is understood.
5. Signatures: per state it reads `information.turtle.asc` (GPG) and
   `information.turtle.factum.sig` (X.509) (`signature_names`, lines 221-226;
   names in `src/container/volume.rs` lines 23-26) and checks them (lines
   727-748). It never opens `information.turtle.sig` or `information.turtle.cer`.
   The X.509 check is `gpgsm --verify <sig> <data>` in a temporary home holding a
   copy of the examiner's trust list (`src/container/x509.rs` lines 420-489);
   only the signature and `information.turtle` are passed (verify.rs line 743),
   so the chain comes from the certificates inside the CMS and trust from the
   local gpgsm trust list; `information.turtle.factum.cer` is not used for
   verification (it is only compared with history copies, lines 762-781).
   Results: invalid FAIL, untrusted root FAIL, signer not valid at signing FAIL,
   gpgsm missing WARN `not_checked` (lines 182-218). There is no code path for a
   raw (non-CMS) signature.
6. Unsigned: only for factum-written containers (lines 749-760, 817-840).
7. Evidence streams: for every `aff4:FileImage` of the newest state (lines
   843-937) the content is read (`content_reader`, `src/container/volume.rs`
   lines 306-336) and its MD5, SHA-1 and SHA-256 (`src/container/stream.rs`
   lines 35-36) are compared with the `aff4:hash` literals of those algorithms
   (verify.rs lines 887-897); a SHA-512 stream hash is not compared. Unreadable
   content FAIL (862-870), size mismatch FAIL (899-905), nothing comparable WARN
   (920-926).

ZipSegment lookup: the member for an ARN is the ARN relative to the volume when
it lies below the volume ARN, otherwise `aff4%3A%2F%2F<rest>`
(`src/container/mod.rs` lines 22-37, "AFF4 Standard v1.0, 5.1 and 5.2"), where
the volume ARN is the ZIP comment (`src/container/zip64.rs` lines 73-80). A
member stored under the literal name `aff4://<uuid>` is not found and the
stream check FAILs with `<path>: its content cannot be read (aff4://<uuid>: its
ZIP member is missing).` (volume.rs lines 313-315, verify.rs lines 263-267 and
866-870).

### Consequence for the lab's containers (prediction, direct test pending)

As read on 2026-11-27, `packages/core/src/coverage_core/builder.py` stores each
evidence member under its literal ARN (`Member(arn, evidence.data)`), as the
draft's section 6.1 example shows (`aff4://28617d0f-…` as a member name), and
writes no ZIP comment. Steps 3 and 4 would pass, step 7 would FAIL for every
evidence file, so even the unmutated baseline would be shown as
`✗ <n> failures`, i.e. Invalid, and the baseline gate would block every other
factum run.

Decision (lead, 2026-11-27): the builder keeps the literal names. Draft section
1.2 "ARN to Zip segment escaping is deprecated" says "In AFF4-L, the prefix
component containing "://" is no longer escaped" (draft lines 74-78), so
factum's lookup of escaped names is recorded as a finding about factum, not
changed in the lab.

### How factum writes its own signature

factum never writes `information.turtle.sig`. On close it writes
`information.turtle.asc` and `information.turtle.pubkey.asc` (GPG), and, when
an X.509 certificate is configured, `information.turtle.factum.sig` and
`information.turtle.factum.cer` (`src/container/volume.rs` lines 185-195;
`src/containers.rs` lines 735-772). The X.509 signature is a detached CMS made
by `gpgsm --detach-sign --armor --include-certs -1` (`src/container/x509.rs`
lines 395-408), i.e. PEM-armored CMS; factum's own script notes "gpgsm writes
CMS as BEGIN SIGNED MESSAGE" (`verify_container.py` line 373), so the label is
not `BEGIN PKCS7`. The `.cer` is the PEM chain: signing certificate,
intermediates, self-signed root (`x509.rs` lines 356-357). The draft's naming
rule `"/information.turtle." + extensible-part + ".sig"` allows the name
`information.turtle.factum.sig` (draft section 10.2 "Container signing").

## Capability table

`packages/core/src/coverage_core/capabilities/factum-rs-2.6.0.toml`,
`mode = "manual"`, `confirmed = false`. It describes "Verify Container…".

| Protection | Value | Evidence and gap |
| --- | --- | --- |
| `primary_hash.sha256` | supported | verify.rs 129-162, line 145 |
| `primary_hash.sha512` | supported | verify.rs line 146. Gap: each algorithm present is checked; removing SHA-512 (M10) leaves SHA-256 checked, which is expected behaviour, not a miss of SHA-512 |
| `secondary_hash.sha256` | supported | verify.rs 449-499, line 481 |
| `secondary_hash.sha512` | supported | verify.rs line 480 |
| `signature.cms` | not_supported | `information.turtle.sig` / `.cer` are never opened (verify.rs 221-226, volume.rs 25-26). factum's CMS check exists only for `information.turtle.factum.sig`, and even there the chain is taken from the CMS and the gpgsm trust list, not from the `.cer` file (x509.rs 420-489, verify.rs 743) |
| `signature.raw` | not_supported | no raw-signature verification anywhere; X.509 is gpgsm CMS only (x509.rs 1-6, 420-489) |
| `stream_hash` | supported | verify.rs 843-937; MD5, SHA-1, SHA-256 only (stream.rs 35-36). Gap: ZipSegment members are looked up under URL-encoded ARNs (mod.rs 22-37), so the lab's literal `aff4://<uuid>` member names are reported as unreadable |

## Manual test protocol (one run)

Prerequisites, once per examiner machine: download the asset for the platform
from the release page, check its SHA-256 against the table above
(`Get-FileHash -Algorithm SHA256 <file>` in PowerShell, `shasum -a 256 <file>`
on macOS), unpack. GnuPG (`gpg`, `gpgsm`) is needed only for signatures factum
itself reads (README line 64); the lab's containers carry none of those.

1. In the lab, open the run and download the mutated container. Save it with
   the extension `.aff4l` or `.aff4`: the file dialog filters on those
   (`src/gui/mod.rs` lines 2301-2304).
2. Start the GUI: `factum --gui` (or the installed shortcut) (`src/main.rs`
   lines 22-23).
3. Help → About Factum. It shows `Factum <version>` (`src/gui/mod.rs` lines
   2233-2241). Record the version exactly; it must read `Factum 2.6.0`,
   otherwise stop: the run would not belong to this capability table.
4. Case → Verify Container… (`src/gui/mod.rs` lines 2137, 2256, 2301), pick the
   file. A progress indicator runs, then a window titled
   `Verify Container <file name>` opens (`src/gui/containers.rs` line 331). A
   dialog `Verification failed: <message>` instead of the window means Error
   (`src/gui/mod.rs` lines 889-905).
5. Record from the window, verbatim:
   - the verdict line at the top (`src/gui/containers.rs` lines 342-360):
     `✓ <n> files verified`, `⚠ <n> warnings`, `✗ <n> failures` or
     `✗ <n> failures, <m> warnings`;
   - the line below it, `<path> · <format>`; expected format
     `AFF4-L v1.0, written by another tool` (lines 361-367);
   - every line under "Failures" and "Warnings".
6. Take one screenshot of the whole window with the verdict line and the
   failure list visible; upload it in the run's manual-result form with the
   version from step 3.
7. Map the shown status. factum's own overall result line decides (owner
   decision, 2026-11-27):
   - `✗` (overall FAIL) → invalid;
   - `✓` (overall OK), or `⚠` only (overall WARN, no failure) → valid; copy
     every warning text into the note. factum itself treats warnings as not
     failing (its script exits 0 when only warnings occur,
     `verify_container.py` lines 9 and 558);
   - "Verification failed" dialog, no window, a crash, or format line
     `AFF4 before AFF4-L v1.0 (not supported)` / `not an AFF4 container` →
     error.
8. The lab then applies the capability table: a mutation whose protection is
   `not_supported` is recorded as Not supported regardless of the verdict.

## Open questions (need direct testing or the owner's decision)

1. ZipSegment member names: decided, the literal names stay (see
   "Consequence for the lab's containers"). Still open: a direct test of
   Verify Container… on a baseline container of each kind, to confirm the
   predicted Invalid baseline.
2. Should `verify_container.py` (headless, exit codes, text output) be a
   separate automated verifier with its own capability table? It is a different
   implementation with different coverage and is predicted to fail on the lab's
   Turtle layout.
3. Signature naming (owner decision). factum reads X.509 only from
   `information.turtle.factum.sig/.cer`. If the lab adds a profile that writes
   the signature under that extensible-part name (allowed by draft section 10.2 "Container signing"),
   factum's CMS check could be measured; its table row would then be
   `supported` with the gap that the chain is taken from the CMS and the gpgsm
   trust list rather than from `.cer`. Raw signatures stay unsupported.
4. Mapping of a WARN-only verdict: decided, valid with the warnings in the
   note (protocol step 7).
5. Direct test of every row of the capability table (then `confirmed = true`).

## Library-path harness

Decision of ADR 0010. The question above, "no headless path", is answered
differently for the library: factum's `lib` target (`Cargo.toml` `[lib]`,
`src/lib.rs`) exports `Factum::verify_container_file`, the one routine the GUI
worker calls (`src/gui/workers.rs` lines 176-206), and the GUI only displays the
returned `ContainerReport` (`src/gui/containers.rs` lines 331-420). The harness
`tools/factum-harness` links the unmodified 2.6.0 vendored source release
(SHA-256 `d09c534a084501a118d1dfe328d1e6e6de8b53e327750e64cd09bb2acd21a32b`,
built without the `gui` feature), makes that call with the GUI's arguments and
prints the report. The verdict mapping is the one of protocol step 7.

- Verifier key `factum-rs-library`, table
  `factum-rs-library-2.6.0.toml` (same protections as the GUI table).
- Results are labelled `path = library` and are never recorded as the manual
  `factum-rs` result. They test the routine, not the GUI.
- Difference from the GUI: an empty temporary case database instead of the
  examiner's; no effect on containers that are not in that database.
- Run on demand with `.github/workflows/library-harness-dataset.yml` (job
  `factum`); the harness is compiled in CI, not on the Windows development
  machine (no Rust toolchain).
- The first dispatch is also the direct test of the "Consequence for the lab's
  containers" prediction (open question 1).
