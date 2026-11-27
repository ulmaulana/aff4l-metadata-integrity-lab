# Research notes

Observations about the draft "AFF4-L Standard v1.0-ALPHA", Revision 1,
September 2026 (github.com/aff4/Standard,
`inprogress/AFF4-L-StandardSpecification-v1.0.md`), made while building the
reference containers. Each note names its evidence. These are observations
about the specification and the reference verifier only; results for
third-party verifiers come from runs recorded by the lab, never from this file.

## 1. The hash file example is not valid Turtle

Section 10.1 shows `:/information.turtle aff4:hash "…"^^aff4:SHA256` with
`@prefix : <aff4://7cbb47d0-…>`. Turtle 1.1 does not allow `/` at the start of
a local name without the escape `\/`. rdflib 7.6.0 rejects the example with
"Bad syntax" (checked 2026-11-27); `:\/information.turtle` and the full IRI
both parse. Section 10.2 (secondary store hashes) has the same form.

Evidence: `packages/core/tests/test_core_turtle.py::test_draft_example_form_is_rejected`
and ADR 0003.

## 2. The namespace is given two ways

Section 4.1 prose: `https://aff4.org/Schema/2022/#`. Every example:
`http://aff4.org/Schema/2022/#`. A reader that honours only one spelling will
not find `aff4l:imports` written with the other, and will therefore not check
secondary stores at all.

## 3. The signature does not cover the hash file

Section 10.2 signs `information.turtle` only. The hash file
`information.turtle.hashes` sits outside the signature. Removing the SHA-512
digest and keeping SHA-256 (mutation M10) leaves a container that a reader
which verifies whatever is recorded will accept. The reference verifier
reports M10 as valid under the SHA-256 profile and invalid under the SHA-512
profile, where its policy requires a SHA-512 digest.

Evidence: `packages/core/tests/test_core_runs.py::test_mutation_results_from_the_reference_verifier`.

## 4. Removing the signature is not detectable from the draft alone

Signing is optional (section 10.2: implementations MAY sign). After the
signature file is removed (M7), a reader following the draft sees an unsigned
container. The reference verifier reports it as valid and notes that
`information.turtle.cer` is present without a signature; it reports invalid
only when the policy requires a signature.

Evidence: `test_mutation_results_from_the_reference_verifier`,
`packages/core/tests/test_core_verifier.py::test_orphan_chain_is_noted` and
`test_unsigned_container_is_valid_but_not_signed`.

## 5. A recomputed hash file defeats the hash alone

Editing `information.turtle` and recomputing the hash file (M2) produces
matching digests; only the signature still fails. The metadata integrity hash
therefore protects against accidental change, not against someone who can
rewrite the container.

Evidence: `test_core_verifier.py::test_recomputed_hash_file_leaves_only_the_signature`.

## 6. A CMS signature from another key can verify on its own

A detached CMS structure carries its signer's certificate. When the signature
is replaced by one from another key (M8), `openssl cms -verify -noverify`
accepts it; the replacement is caught only by validating the signer's chain
against `information.turtle.cer`. A verifier that checks the CMS signature but
not the chain would miss M8.

Evidence: `test_core_verifier.py::test_signature_from_another_key_breaks_the_chain`.

## 7. No threat model and no reader obligations

The draft defines what a writer stores (hash file MUST, signature MAY) but not
what a reader must verify. Which of the protections a verifier checks is
therefore an implementation choice, which is exactly what the coverage matrix
measures.
