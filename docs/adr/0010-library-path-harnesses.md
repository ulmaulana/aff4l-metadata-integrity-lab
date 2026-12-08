# ADR 0010: Library-path harnesses for factum-rs and Gemino

Status: proposed, awaiting the project owner's acceptance

## Context

factum-rs 2.6.0 and Gemino 2.11.0 verify AFF4-L containers only from their
graphical interfaces, so their columns were manual (docs/verifiers/factum-rs-2.6.0.md,
docs/verifiers/gemino-2.11.0.md) and the examiner cannot test them by hand on
every container. CLAUDE.md forbids patching, forking or wrapping a third-party
verifier in a way that changes its verdict. aff4-forensic is already measured
through a small harness around its library (ADR 0006,
`tools/aff4-forensic-harness`). The feasibility reading for the other two is in
the source: in both tools the code that decides a verdict is a plain function,
and the GUI only displays what it returns.

## Decision

Two harnesses call, from the released and unmodified source, exactly the
routine the GUI calls, with the arguments the GUI passes, and print one JSON
object with the contract of `tools/aff4-forensic-harness`:

- `tools/factum-harness` (Rust): `Factum::verify_container_file` of factum
  2.6.0, as `src/gui/workers.rs` `verify_container` calls it. The factum
  source is the `factum-2.6.0-vendored-source.tar.gz` release asset, checked
  against SHA-256 `d09c534a084501a118d1dfe328d1e6e6de8b53e327750e64cd09bb2acd21a32b`
  and built offline from its own `vendor/` directory, without the `gui` feature.
- `tools/gemino-harness` (Python): `number_of_items`, `GetSummaryThread.run`
  and `VerifyThread.run` of Gemino at tag v2.11.0 (commit
  `7f36d1a5011fb4afcddc3aa400d6c952669fa9eb`) with the pyaff4 fork at commit
  `b28f5a2ccd3504145e10a0d4901cd2daf2211fb4`, in a throwaway virtual
  environment created by CI. Signals go to a list; no widget, event loop or
  display is used. Its requirements are never added to the workspace
  `pyproject.toml` or `uv.lock`.

Both run only in the manually dispatched workflow
`.github/workflows/library-harness-dataset.yml` on the report dataset with
`coverage-lab run --recipes`.

These measurements test the verification routine the GUI invokes, not the GUI.
They are therefore:

- registered as separate verifiers, `factum-rs-library` and `gemino-library`
  (display names "factum-rs (library path)" and "Gemino (library path)"), with
  their own capability tables whose protections equal the GUI tables, so a
  library-path result is never mixed with a manual GUI result of `factum-rs`
  or `gemino`;
- labelled in every manifest: the verifier name says "library path", and each
  outcome carries `details.path = "library"` and `details.measures`, a
  sentence naming the routine called and stating that the GUI was not run.
  The stored `mode` stays `automated` (a new stored value would change the
  database enumeration for no gain);
- mapped to a verdict by the rule already decided for the manual protocol
  (factum: overall FAIL is invalid, OK or WARN is valid, an error or an
  unsupported format line is error; Gemino: `done` is valid, `error_hash` is
  invalid, an exception is error). The adapter rejects an object whose verdict
  contradicts its own recorded checks.

## Consequences

- Both tools get an automated, repeatable column that anyone can reproduce
  from pinned upstream sources. The manual GUI results stay possible and stay
  separate; where both exist, a difference between them is a finding.
- Limits. The GUI process, the event loop, the examiner's own factum case
  database and gpg home, and the Windows and macOS builds are not exercised.
  The factum harness opens an empty temporary case database (the GUI opens the
  examiner's); the case-log comparison inside the call applies only to a
  container whose UUID is in that database, which no lab container is. Gemino
  runs on Linux with Python 3.13 and a dependency set pinned by the harness
  (Gemino pins only its frameworks; pycryptodome is held at 3.23.0 because
  4.x breaks pyaff4's pycryptoplus). Gemino's `run()` bodies are executed on
  the calling thread instead of a `QThread`; the code is identical.
- Gemino finds 0 FileImages in the lab's v1.0 containers and reports "Done"
  (checked on two dataset containers during development); this is a recorded
  behaviour of the tool, not a harness artefact, and the table's `stream_hash`
  row stays `supported` until the dataset run is compared with it.
- The capability tables start as `confirmed = false`; a dataset run is the
  direct test the source-reading docs list as open.
- The harnesses are Linux CI artefacts like the aff4-forensic one; the service
  never runs them (ADR 0006), and the CLI imports their manifests.
