# Verifier: Gemino 2.11.0

Research date: 2026-11-27. Status: from public documentation and source,
direct test pending. No Gemino binary has been run.

## What it is

Gemino is a "file duplicator with advanced capabilities useful for copying
forensics datasets and doing logical acquisitions" by Francesco Servida,
GPL-3.0, written in Python with PySide6 (README at tag v2.11.0, lines 29-42;
`requirements/base.txt` line 2). It creates AFF4-L containers and can "verify
and open AFF4-L containers created by gemino itself, pyAFF4 and Magnet Axiom"
(README line 79). It is a graphical tool for macOS and Windows; the lab runs it
in manual mode.

Public documentation found:

| Source | URL | What it says |
| --- | --- | --- |
| Release notes v2.11.0 (2026-04-07T08:32:34Z) | https://github.com/fservida/gemino/releases/tag/v2.11.0 | "Implemented optional CSV report with file metadata" (PR #32) and "Implement AFF4-L container hashes" (PR #33) |
| PR #33 | https://github.com/fservida/gemino/pull/33 | "Implement container hashes based on https://github.com/fservida/pyaff4/commit/faa1361b48616bad8c63c0c13cba1e4e080dee77 and https://github.com/fservida/pyaff4/commit/b28f5a2ccd3504145e10a0d4901cd2daf2211fb4" |
| Project page | https://francescoservida.ch/gemino/ | The README text: AFF4-L creation with ZipSegments only, verification of containers from Gemino, pyAFF4 and Magnet Axiom; no version number and no description of which checks verification performs (fetched 2026-11-27) |
| README at the tag | https://github.com/fservida/gemino/blob/v2.11.0/README.md | Same as the project page; store links |
| DFRWS article "Introducing container hashes for AFF4-L" | https://dfrws.org/introducing-container-hashes-for-aff4-l/ | Not read: the site answered HTTP 403 to the automated fetch on 2026-11-27. Nothing in this document relies on it |

There is no user manual that lists the checks of "Verify AFF4-L Container".
What it verifies was therefore read from the source at tag `v2.11.0` (commit
`7f36d1a5011fb4afcddc3aa400d6c952669fa9eb`, the merge of PR #33) and the
pyaff4 fork commit it pins.

## Obtaining the exact version

- GitHub release assets (digests from
  `GET https://api.github.com/repos/fservida/gemino/releases`, 2026-11-27; the
  binaries were not downloaded):
  - `gemino.dmg` (macOS): `1ad730e900134ec221b3f52afdfef6284a499c06ad5fc41616977a57470367e2`
  - `geminoSetup.exe` (Windows): `8cca296188633f99e4604c29cfdd70c4a881df644ecb7fe65133110ea5c1299e`
- Also offered through the Mac App Store (id 6478332524) and the Microsoft
  Store (9NWJQGNCPJPW) (README lines 4-8, 113). Store builds may update
  themselves; use the GitHub assets and check the About dialog.
- `src/main/python/gemino/vars.py` line 1: `VERSION = "2.11.0"`.
- The verifier logic lives in a pinned fork of pyaff4:
  `pyaff4 @ git+https://github.com/fservida/pyaff4@b28f5a2ccd3504145e10a0d4901cd2daf2211fb4`
  (`requirements/base.txt` line 4).

## What "Verify AFF4-L Container" checks (source reading)

Entry: menu Tools → Verify AFF4-L Container
(`src/main/python/gemino/widgets/main/main_window.py` lines 45-48), which runs
`VerifyThread.verify_aff4` (`src/main/python/gemino/threads/copy/logical/copy.py`
lines 926-1063). Paths below are relative to `src/main/python/gemino/` for
Gemino and to the repository root for the pyaff4 fork.

1. Opens the container with the fork's
   `container.Container.openURNtoContainer` (copy.py lines 961-963).
2. Container metadata hash: `resolver.read_metadata_hashes` and
   `resolver.verify_container_metadata_integrity` (copy.py lines 968-992). In
   the fork (`pyaff4/data_store.py` lines 553-600) these read the ZIP member
   `container.hashes`, a JSON object written by Gemino as
   `{"md5": …, "sha1": …, "sha256": …}` over the bytes of `information.turtle`
   (lines 553-565), and recompute MD5, SHA-1 and SHA-256 of
   `information.turtle` for the keys present (lines 578-600). If
   `container.hashes` is absent the stored list is empty and the result counts
   as verified (lines 567-576 and 578-600); the log then says
   `Container does not contain metadata hashes` (copy.py lines 970-974).
3. Evidence streams: for every image the fork's `LinearHasher2` recomputes each
   stored `aff4:hash` of the stream and reports mismatches
   (copy.py lines 994-1038; fork `pyaff4/linear_hasher.py` lines 148-163). The
   fork's hash table includes SHA-256 and SHA-512 (`pyaff4/hashes.py` lines
   21-37, 60-61).
4. Result: status `error_hash` if any file failed or the metadata check failed,
   otherwise `done` (copy.py lines 1031-1059).

Not checked: `information.turtle.hashes`, secondary stores (`aff4l:imports`),
`information.turtle.sig`, `information.turtle.cer`. Command:
`grep -rn -i -E 'information\.turtle\.hashes|turtle\.sig|turtle\.cer|imports|x509|pkcs7|signature'`
over the fork's `pyaff4/` and Gemino's `src/main/python` (2026-11-27): no
verification code matches; the only hits are an import comment in
`pyaff4/__init__.py`, the X.509 key bag of encrypted containers
(`pyaff4/keybag.py`) and a lexicon constant.

Format detection in the fork (`pyaff4/container.py` lines 114-123 and
227-236): a `version.txt` of version 1.1 selects the standard logical
container; any other version with FileImages takes the pre-standard
("scudette's winpmem") logical branch with the `pmemlogical` lexicon. AFF4-L
v1.0 containers, including the lab's, carry `major=2`, `minor=1`, so they take
the pre-standard branch. Whether Gemino then lists and hashes the lab's
FileImages at all is unknown and must be tested directly; PRD F6 already
excludes upstream pyaff4 because it cannot read v1.0 containers.

## Capability table

`packages/core/src/coverage_core/capabilities/gemino-2.11.0.toml`,
`mode = "manual"`, `confirmed = false`.

| Protection | Value | Evidence and gap |
| --- | --- | --- |
| `primary_hash.sha256` | not_supported | Gemino checks the legacy `container.hashes` JSON (MD5, SHA-1, SHA-256), not the draft's `information.turtle.hashes` (fork `pyaff4/data_store.py` 553-600; search above) |
| `primary_hash.sha512` | not_supported | as above; `container.hashes` has no SHA-512 entry (data_store.py 553-565) |
| `secondary_hash.sha256` | not_supported | no `aff4l:imports` handling (search above) |
| `secondary_hash.sha512` | not_supported | as above |
| `signature.cms` | not_supported | no signature verification code (search above) |
| `signature.raw` | not_supported | as above |
| `stream_hash` | supported | copy.py 994-1038, fork linear_hasher.py 148-163. Gap: the fork reads version 2.1 containers through its pre-standard logical branch (container.py 227-236), so whether the lab's FileImages are found is open |

A lab container has no `container.hashes`, so Gemino is expected to report the
metadata as verified without checking it (step 2). That outcome is consistent
with the table (`not_supported`), not a detection.

## Manual test protocol (one run)

Prerequisites, once per examiner machine: install Gemino 2.11.0 from the
GitHub release (`geminoSetup.exe` on Windows, `gemino.dmg` on macOS) after
checking the SHA-256 above (`Get-FileHash -Algorithm SHA256 <file>` in
PowerShell, `shasum -a 256 <file>` on macOS).

1. In the lab, open the run and download the mutated container. Save it with
   the extension `.aff4`: the open dialog filters on `AFF4-L Containers (*.aff4)`
   (main_window.py lines 134-139).
2. Start Gemino. Open Help → About (main_window.py lines 40-43). The dialog
   shows `v<version>` and the Python version (lines 55-63). Record the version
   exactly; it must read `v2.11.0`, otherwise stop.
3. Tools → Verify AFF4-L Container (lines 45-48). In the dialog
   "Select AFF4-L Container to Verify" pick the file.
4. If a box titled "Unable to Verify" appears ("An error occurred while
   opening the container. It is possible the container is not in AFF4-L format
   or corrupted.", lines 171-178), record its text and its details: result
   Error.
5. Otherwise a progress view shows the container with a status label
   (`widgets/common/volume_progress.py` lines 10-19). Wait until it reads
   `Done` or `Hash Verification Error`. If it stays at `Preparing` or
   `Verifying Hash` for more than 10 minutes, record Error (the thread re-raises
   exceptions instead of reporting them, copy.py lines 935-941).
6. Press "Show Log" (volume_progress.py lines 84-85, 301-308) and record the
   log verbatim: the `Container Metadata Hashes` block, the
   `Verification Report` block, and the closing line
   (`Verification successful for <n> files and container metadata (if existing).`
   or `Verification Failed for <n> files:` with the per-file lines). Record the
   number of files `<n>`: if it is 0 although the container holds evidence
   files, note it; the run still records what Gemino reported.
7. Take one screenshot showing the status label and the log; upload it with the
   version from step 2 in the run's manual-result form.
8. Map the shown status:
   - `Done` → valid;
   - `Hash Verification Error` → invalid;
   - "Unable to Verify", a crash, or a hang (step 5) → error.
9. The lab then applies the capability table: every protection except
   `stream_hash` is `not_supported`, so those mutations are recorded as Not
   supported regardless of the status.

## Open questions (need direct testing or the owner's decision)

1. Does Gemino 2.11.0 open the lab's AFF4-L v1.0 containers (`major=2`,
   `minor=1`) and list their FileImages, given the fork's pre-standard branch?
   Run the baseline and M11 and compare `<n>` with the number of evidence files.
2. `container.hashes`: decided (owner, 2026-11-27), the legacy member stays out
   of the lab's containers, because the lab tests only AFF4-L v1.0 Alpha (PRD
   section 2, non-goals). Gemino's metadata-hash check is therefore never
   exercised, which the table records as `not_supported`.
3. The DFRWS article could not be read (HTTP 403 to automated access); an
   examiner should read it in a browser and add its citation if needed.
4. Direct test of every row (then `confirmed = true`).

## Library-path harness

Decision of ADR 0010. In Gemino the verification is plain functions with Qt
only for signalling. The harness `tools/gemino-harness` runs, from an unmodified
checkout of tag v2.11.0 (commit `7f36d1a5011fb4afcddc3aa400d6c952669fa9eb`) and
the pinned pyaff4 fork, the three routines the GUI runs for Tools -> Verify
AFF4-L Container: `number_of_items`, `GetSummaryThread.run` and
`VerifyThread.run` (`main_window.py` lines 121-175, `progress_window.py` lines
151-154). Signals go to a list; no widget, event loop or display is used. The
verdict follows the final status the progress window shows: `done` is valid,
`error_hash` is invalid, an exception is error (protocol step 8).

- Verifier key `gemino-library`, table `gemino-library-2.11.0.toml` (same
  protections as the GUI table).
- Results are labelled `path = library` and are never recorded as the manual
  `gemino` result. They test the routines, not the GUI.
- Environment: Linux, Python 3.13, a throwaway virtual environment built from
  `tools/gemino-harness/requirements.txt` (pycryptodome held at 3.23.0, see
  that file). Run on demand with
  `.github/workflows/library-harness-dataset.yml` (job `gemino`).
- Answer to open question 1, from a development run on two dataset containers
  (a reference container and one mutated container, each with `major=2`,
  `minor=1`): `GetSummaryThread` found 0 images and `VerifyThread` ended with
  `done` ("Verification successful for 0 files and container metadata (if
  existing)"). The dataset run records it for every container.
- Consequence of the step 8 mapping: `done` is recorded as valid whatever the
  number of files Gemino hashed, so a `stream_hash` mutation that Gemino does
  not see is recorded as Missed, which is what the tool reported; the
  metadata rows stay Not supported from the table. Whether `stream_hash`
  should be `not_supported` for these containers is the owner's decision
  (open question 1); each run keeps the file count and log in its checks.
