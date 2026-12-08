# Test protocol

How a coverage experiment is run, so that anyone can repeat it and get the same
mutated containers. The specification under test is the draft "AFF4-L
Standard v1.0-ALPHA", Revision 1, September 2026.

## 1. Reference containers

Build one container per signature form. Both use the bundled sample files
(demonstration data), a secondary store and both digest algorithms:

```powershell
uv run coverage-lab build reference-cms.aff4l --signature cms --format json
uv run coverage-lab build reference-raw.aff4l --signature raw --format json
```

Record the JSON output: volume ARN, container digest, seed, build time and
signature form. The test certificate chain is generated per container and its
private key is discarded after signing.

Check both with the reference verifier before going further; each must report
Valid:

```powershell
uv run coverage-lab verify reference-cms.aff4l --require-hash sha256 --require-hash sha512
uv run coverage-lab verify reference-raw.aff4l --require-hash sha256 --require-hash sha512
```

## 2. Profiles

A run is made under a profile: a digest algorithm (SHA-256 or SHA-512) and the
signature form of its source. Two sources and two algorithms give four
profiles. The profile decides which protection covers each mutated element
(`coverage_core.mutations.CATALOG[...].covering`), and the reference verifier
requires the profile's algorithm to be recorded.

## 3. Mutations and their defaults

Each mutation is prepared into a recipe and applied to its source. Defaults
used when no value is chosen:

| Id | Default change |
| --- | --- |
| M1 | First plain string literal of `information.turtle` (the volume's `aff4:stored`), value + " (mutated)" |
| M2 | As M1, then every recorded digest of `information.turtle` in the hash file recomputed |
| M3 | First plain string literal of the first secondary store, value + " (mutated)" |
| M4 | As M3, then the secondary store's digests in `information.turtle` updated |
| M5 | The profile algorithm's digest in the hash file with its lowest bit flipped |
| M6 | `information.turtle.hashes` removed |
| M7 | `information.turtle.sig` removed (the chain stays) |
| M8 | Signature replaced by one in the same form from a freshly generated chain |
| M9 | `information.turtle.cer` replaced by a freshly generated chain |
| M10 | Every SHA-512 digest of `information.turtle` removed from the hash file |
| M11 | First evidence member, byte 0 XOR 0x01 |
| M12 | No change; the mutated container is the source |

Recipes are stored with every run and replay byte-identically
(`coverage-lab replay`). M5 depends on the profile algorithm, so it yields one
mutated container per algorithm; all other mutations yield one per source.

## 4. Runs

For each mutated container and each verifier, one run:

1. Run M12 first. A verifier's other runs for that profile count only when its
   baseline verdict is Valid (ADR 0002).
2. The reference verifier runs inside the service (Vercel function, or the
   local api during development and the presentation) with a fresh temporary
   directory and a 60 second timeout, without network isolation; every
   manifest records `sandboxed: false` (ADR 0006).
   The aff4-forensic harness runs outside the service: download the run set's
   import plan and source containers, then run
   `uv run coverage-lab execute-plan plan.json sources --output manifests.json`
   on Linux (CI builds the harness), and import `manifests.json` into the run
   set. The service accepts a manifest only if its recipe and container
   digests match its own mutation, recomputes the result from its capability
   table and marks the run as imported.
3. Manual verifiers: download the mutated container, follow the verifier's
   protocol in `docs/verifiers/`, and record the verdict exactly as shown, the
   tool version from its About dialog, and a screenshot or log. Manual results
   are marked as manually recorded everywhere.
   For a full experiment, record one row per distinct container in a table and
   import it with the CLI instead of filling every run form (see "Importing
   recorded manual results" in `docs/verifiers/README.md`). Runs with
   identical container bytes share one observation; the shown text, the
   screenshot file name and its SHA-256 are stored with every run.
4. Record what the verifier reported, never what it should have reported:
   - reported invalid → Detected;
   - reported valid → Missed;
   - crashed, timed out or printed output the adapter cannot parse → Error;
   - Not supported only when the verifier's capability table for that version
     says it does not implement any protection covering the element.
   When a capability table is not yet confirmed by direct testing, the run is
   recorded from the verdict and flagged "capability unconfirmed".

## 5. Reporting

Coverage for a verifier is "detected / supported" per profile, shown as a
fraction, never as a ranking. Report every verifier's version, the OpenSSL
version, whether runs were sandboxed, and the capability table source.
Export the run set as CSV and JSON with all manifests.

The whole automated part can be reproduced from a terminal:

```powershell
uv run coverage-lab run reference-cms.aff4l reference-raw.aff4l --format json --output runs.json --out-dir mutated
uv run coverage-lab matrix runs.json --hash sha256 --signature-form cms
uv run coverage-lab matrix runs.json --hash sha512 --signature-form raw
```

M8 and M9 generate fresh material on every `run`. To run verifiers on stored
mutated containers instead, replay their recipes with `--recipes`; each recipe
must reproduce its stored container byte for byte, and the hash profile of a
run is the `<hash>` part of its file name. `--csv-output` writes the CSV from
the same execution:

```powershell
uv run coverage-lab run reference-cms.aff4l reference-raw.aff4l --recipes mutated --format json --output runs.json --csv-output runs.csv
```

## 6. Ablation study (R5)

Each configuration of `docs/research gap.md` section 6 can be built by name;
`--signature` then only chooses the form of a signed configuration:

```powershell
uv run coverage-lab build a2-cms.aff4l --config A2 --signature cms --seed ablation
```

`ablation` builds every configuration for both signature forms, runs the
mutation catalog with the reference verifier (add `--verifier` for others),
and writes `containers/`, `mutated/` (containers and recipes), `runs-1.json`
(every manifest with its configuration), and `ablation.csv`, `ablation.json`
and `ablation.md`. The table is computed from `runs-1.json`, per verifier,
hash profile and signature form.

```powershell
uv run coverage-lab ablation ablation-out --seed ablation --run-set-id ablation-2026-12
```

A mutation that targets an element the configuration lacks is not run and is
listed as `n/a`; it is excluded from the fractions (ADR 0009). A verifier's
fraction counts only when its baseline run (M12) is valid in that
configuration; otherwise the table says "not counted".

The seed fixes the resource names, so an unsigned configuration rebuilds byte
for byte. A signed configuration gets a newly generated test key at every
build, so its bytes differ between builds: keep `containers/` and `mutated/`
and replay them with `repeat --recipes` (section 7), which skips the
mutations the ablation listed as `n/a`.

## 7. Repeatability (R6)

Run the same plan three times on the same stored containers and compare. The
mutated bytes are identical in every repeat because each pass replays the
stored recipes:

```powershell
uv run coverage-lab run reference-cms.aff4l --out-dir mutated --format json --output runs.json
uv run coverage-lab repeat reference-cms.aff4l --recipes mutated --out-dir repeat-out --times 3
```

`repeat` writes `runs-1.json` to `runs-3.json` and `agreement.csv`,
`agreement.json` and `agreement.md`. `ablation --repeats 3` does the same for
the ablation containers. Agreement can also be computed from any saved run
exports:

```powershell
uv run coverage-lab agreement runs-1.json runs-2.json runs-3.json --out-dir agreement-out
```

A cell agrees when every repeat recorded the same result (the baseline verdict
for M12). A disagreement lists the run id of each repeat. Every table export
carries the specification revision, the verifier versions and the export time.
