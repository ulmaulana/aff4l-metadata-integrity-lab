# Dataset

AFF4-L evidence containers for the experiment, generated on 2026-12-08 with
AFF4-L Coverage Lab 1.0.0 against the draft "AFF4-L Standard v1.0-ALPHA",
Revision 1, September 2026. Every file here is produced by the lab's builder
and mutator; the evidence content is the bundled demonstration data, not real
case material.

## `reference/`

Two reference containers, one per signature form. Each has a secondary
metadata store (`information.turtle.2`), SHA-256 and SHA-512 digests, a
signature and a test certificate chain generated per container (the private
key was discarded after signing).

| File | Signature form | Container SHA-256 |
| --- | --- | --- |
| `reference-cms.aff4l` | detached CMS | `2c2fd8e17311b0fc534462737906de8a9e97019d0a5b6f06c53c9f1b4a531617` |
| `reference-raw.aff4l` | raw RSASSA-PKCS1-v1_5 / SHA-256 | `779a4cb73a9c415d9122a665c9efc3cbab7033214182f0c141721ed9de359859` |

`*.build.json` holds each container's volume ARN, digest, seed and build time.
Both verify as Valid with the reference verifier when SHA-256 and SHA-512 are
required.

## `mutated/`

48 mutated containers: 12 mutations (M1-M12) x 2 sources x 2 hash profiles
(SHA-256, SHA-512). File names follow
`<source>-<mutation>-<hash>.aff4l`. Each has a `.recipe.json` next to it that
replays the change byte-identically:

```powershell
uv run coverage-lab replay docs\report\dataset\reference\reference-cms.aff4l docs\report\dataset\mutated\reference-cms-M1-sha256.recipe.json replayed.aff4l
```

The mutations are defined in `docs/test-protocol.md`, section 3. M8 and M9
generate a fresh certificate chain, so a new run produces different bytes for
those two; the recipes stored here reproduce these exact files.
`coverage-lab run --recipes docs\report\dataset\mutated` runs verifiers on
these exact files; `.github/workflows/aff4-forensic-dataset.yml` uses it for
the aff4-forensic runs.
