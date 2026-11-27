# ADR 0003: How the builder and the reference verifier read the draft

Status: accepted, 2026-11-27

## Context

The draft "AFF4-L Standard v1.0-ALPHA", Revision 1, September 2026 is the
specification under test. It is internally inconsistent in several places that
affect what a builder writes and what a reader accepts. No official v1.0
reference images were available on 2026-11-27, so the draft's rule that the
reference images take precedence cannot be applied.

## Decisions

1. **Namespace.** Section 4.1 names `https://aff4.org/Schema/2022/#` in prose;
   every example uses `http://aff4.org/Schema/2022/#`. The builder writes the
   example form. The reference verifier honours both for `aff4l:imports`, as
   section 4.1 allows readers to do.
2. **Lexicon.** Section 4.1 lists FileImage and the file name properties as new
   lexicon items, while section 1.1 and every example use the `aff4:`
   namespace for them. The builder follows the examples and section 1.1:
   `aff4:FileImage`, `aff4:Image`, `aff4:ZipSegment`, `aff4:fileName`,
   `aff4:originalPathName`, `aff4:size`, `aff4:lastWritten`, `aff4:hash`,
   `aff4:stored`, `aff4:contains`; `aff4l:imports` for secondary stores.
3. **Resource names in Turtle.** The draft's examples write
   `:/information.turtle` with `@prefix : <aff4://...>`. A `/` cannot start a
   prefixed local name in Turtle 1.1 without the escape `\/`, and rdflib 7.6
   rejects the example (checked 2026-11-27). The builder writes full IRIs, for
   example `<aff4://<volume>/information.turtle>`. The reference verifier
   parses strictly and reports a hash file in the draft's literal form as not
   valid Turtle.
4. **Volume ARN.** Taken from the subject typed `aff4:ZipVolume` in the
   primary store, falling back to `container.description`. Secondary store
   member names come from the imported resource name minus the volume ARN.
5. **Signature content form.** The draft requires PEM but not a content form.
   The lab writes detached CMS (`-----BEGIN PKCS7-----`, signer certificate
   embedded) or a raw signature under the PEM label `SIGNATURE`
   (RSASSA-PKCS1-v1_5 with SHA-256 for RSA keys, DER-encoded ECDSA with
   SHA-256 for P-256 keys). The reference verifier detects the form from the
   PEM label and records it in every report.
6. **Signature checks.** Two checks per signature: the signature over
   `information.turtle` (CMS with `openssl cms -verify -binary -noverify`,
   because cryptography 50 cannot verify PKCS#7; raw with cryptography), and
   the chain from the signer up to a self-signed root found in
   `information.turtle.cer` (cryptography's X.509 path validation, because
   `openssl cms` in OpenSSL 3.0 cannot take untrusted intermediates). The
   root inside the container is the trust anchor, so the chain check proves
   completeness and internal consistency, not trust by a third party.
7. **Optional signature.** An unsigned container is reported as not signed,
   not as invalid, unless the caller's policy requires a signature. This
   follows the draft (section 10.2: implementations MAY sign).
8. **Required algorithm.** The run profile's digest algorithm must be recorded
   in the hash file and for every secondary store; a mismatch in any recorded
   digest makes the container invalid.
9. **Stream hashes.** Linear hashes of ZIP-segment streams (section 6.1) are
   checked as the control for M11.

## Consequences

- Containers built by the lab parse with any conforming Turtle parser.
- Verifiers that accept only the draft's literal example syntax will fail on
  the lab's containers; that would show up as Error or Missed results and is
  itself a finding to report.
