import datetime as dt
from collections.abc import Callable

import pytest

from coverage_core.mutations import MutationId, MutationRequest, mutate
from coverage_core.pki import KeyType, generate_test_chain, sign
from coverage_core.profile import Profile
from coverage_core.spec import (
    CERTIFICATE_FILE,
    HASH_FILE,
    PRIMARY_METADATA,
    SIGNATURE_FILE,
    HashAlgorithm,
    SignatureForm,
)
from coverage_core.verifier import CheckKind, Outcome, VerificationPolicy, verify
from coverage_core.zipio import Container, Member, read_container

SHA256_CMS = Profile(HashAlgorithm.SHA256, SignatureForm.CMS)
SHA256_RAW = Profile(HashAlgorithm.SHA256, SignatureForm.RAW)


def _outcomes(
    container: Container, kind: CheckKind, policy: VerificationPolicy | None = None
) -> list[Outcome]:
    report = verify(container, policy)
    return [check.outcome for check in report.checks if check.kind is kind]


@pytest.mark.openssl
def test_valid_signed_container_reports_every_check(cms_source: bytes) -> None:
    report = verify(read_container(cms_source))
    assert report.valid
    kinds = {check.kind for check in report.checks}
    assert kinds == {
        CheckKind.PRIMARY_HASH,
        CheckKind.SECONDARY_HASH,
        CheckKind.SIGNATURE,
        CheckKind.CHAIN,
        CheckKind.STREAM_HASH,
    }
    assert report.signature_forms == (SignatureForm.CMS,)
    assert report.openssl_version is not None
    assert report.commands
    assert report.to_dict()["spec_revision"] == (
        "AFF4-L Standard v1.0-ALPHA, Revision 1, September 2026"
    )


def test_raw_form_needs_no_openssl(raw_source: bytes) -> None:
    report = verify(read_container(raw_source))
    assert report.valid
    assert report.commands == ()
    assert report.openssl_version is None


def test_unsigned_container_is_valid_but_not_signed(unsigned_source: bytes) -> None:
    container = read_container(unsigned_source)
    assert _outcomes(container, CheckKind.SIGNATURE) == [Outcome.ABSENT]
    assert verify(container).valid
    assert _outcomes(
        container, CheckKind.SIGNATURE, VerificationPolicy(require_signature=True)
    ) == [Outcome.INVALID]


def test_primary_edit_is_a_mismatch(raw_source: bytes) -> None:
    mutated = mutate(MutationRequest(MutationId.M1, SHA256_RAW), raw_source).container
    assert _outcomes(mutated, CheckKind.PRIMARY_HASH) == [Outcome.MISMATCH, Outcome.MISMATCH]
    assert _outcomes(mutated, CheckKind.SIGNATURE) == [Outcome.INVALID]


def test_recomputed_hash_file_leaves_only_the_signature(raw_source: bytes) -> None:
    mutated = mutate(MutationRequest(MutationId.M2, SHA256_RAW), raw_source).container
    assert _outcomes(mutated, CheckKind.PRIMARY_HASH) == [Outcome.MATCH, Outcome.MATCH]
    assert _outcomes(mutated, CheckKind.SIGNATURE) == [Outcome.INVALID]
    assert _outcomes(mutated, CheckKind.CHAIN) == [Outcome.VALID]


def test_secondary_edit_is_a_secondary_mismatch(raw_source: bytes) -> None:
    mutated = mutate(MutationRequest(MutationId.M3, SHA256_RAW), raw_source).container
    assert Outcome.MISMATCH in _outcomes(mutated, CheckKind.SECONDARY_HASH)
    assert _outcomes(mutated, CheckKind.PRIMARY_HASH) == [Outcome.MATCH, Outcome.MATCH]


def test_missing_hash_file(raw_source: bytes) -> None:
    mutated = mutate(MutationRequest(MutationId.M6, SHA256_RAW), raw_source).container
    assert _outcomes(mutated, CheckKind.PRIMARY_HASH) == [Outcome.MISMATCH]


def test_required_algorithm_must_be_recorded(make_container: Callable[..., bytes]) -> None:
    only_256 = read_container(make_container(form=None, algorithms=(HashAlgorithm.SHA256,)))
    assert verify(only_256).valid
    report = verify(
        only_256, VerificationPolicy(required_algorithms=frozenset({HashAlgorithm.SHA512}))
    )
    assert not report.valid
    assert any(
        c.kind is CheckKind.PRIMARY_HASH and c.algorithm == "sha512" and c.recorded is None
        for c in report.checks
    )


def test_evidence_edit_is_a_stream_hash_mismatch(raw_source: bytes) -> None:
    mutated = mutate(MutationRequest(MutationId.M11, SHA256_RAW), raw_source).container
    assert Outcome.MISMATCH in _outcomes(mutated, CheckKind.STREAM_HASH)


@pytest.mark.openssl
def test_signature_from_another_key_breaks_the_chain(cms_source: bytes) -> None:
    mutated = mutate(MutationRequest(MutationId.M8, SHA256_CMS), cms_source).container
    # The CMS carries the other signer's certificate, so the signature itself
    # verifies; the chain to the container's root does not.
    assert _outcomes(mutated, CheckKind.SIGNATURE) == [Outcome.VALID]
    assert _outcomes(mutated, CheckKind.CHAIN) == [Outcome.INVALID]
    assert not verify(mutated).valid


def test_raw_signature_from_another_key_is_invalid(raw_source: bytes) -> None:
    mutated = mutate(MutationRequest(MutationId.M8, SHA256_RAW), raw_source).container
    assert _outcomes(mutated, CheckKind.SIGNATURE) == [Outcome.INVALID]


@pytest.mark.openssl
def test_replaced_chain_is_invalid(cms_source: bytes) -> None:
    mutated = mutate(MutationRequest(MutationId.M9, SHA256_CMS), cms_source).container
    assert _outcomes(mutated, CheckKind.CHAIN) == [Outcome.INVALID]


def test_missing_chain_is_invalid(raw_source: bytes) -> None:
    container = read_container(raw_source).remove(CERTIFICATE_FILE)
    assert _outcomes(container, CheckKind.SIGNATURE) == [Outcome.INVALID]
    assert _outcomes(container, CheckKind.CHAIN) == [Outcome.INVALID]


def test_orphan_chain_is_noted(raw_source: bytes) -> None:
    container = read_container(raw_source).remove(SIGNATURE_FILE)
    report = verify(container)
    assert report.valid
    assert "certificate chain present without a signature" in report.notes


def test_unrecognized_signature_form(raw_source: bytes) -> None:
    container = read_container(raw_source).replace_data(SIGNATURE_FILE, b"plain bytes")
    assert _outcomes(container, CheckKind.SIGNATURE) == [Outcome.INVALID]


def test_named_signer_pairs_are_checked(raw_source: bytes) -> None:
    container = read_container(raw_source)
    primary = container.data(PRIMARY_METADATA)
    assert primary is not None
    second = generate_test_chain(KeyType.ECDSA_P256, "Second", dt.datetime.now(dt.UTC))
    container = Container.of(
        [
            *container.members,
            Member("information.turtle.name2.sig", sign(SignatureForm.RAW, primary, second)),
            Member("information.turtle.name2.cer", second.chain_pem()),
        ]
    )
    report = verify(container)
    assert report.valid
    assert [c.member for c in report.checks if c.kind is CheckKind.SIGNATURE] == [
        SIGNATURE_FILE,
        "information.turtle.name2.sig",
    ]


def test_missing_primary_store(raw_source: bytes) -> None:
    container = read_container(raw_source).remove(PRIMARY_METADATA)
    report = verify(container)
    assert not report.valid
    assert report.volume_arn is not None  # from container.description


def test_invalid_turtle_primary_still_checks_digests(raw_source: bytes) -> None:
    container = read_container(raw_source).replace_data(PRIMARY_METADATA, b"<unterminated")
    report = verify(container)
    assert not report.valid
    assert any(c.kind is CheckKind.STRUCTURE for c in report.checks)
    assert _outcomes(container, CheckKind.PRIMARY_HASH) == [Outcome.MISMATCH, Outcome.MISMATCH]


def test_invalid_hash_file(raw_source: bytes) -> None:
    container = read_container(raw_source).replace_data(HASH_FILE, b"<<<")
    assert _outcomes(container, CheckKind.PRIMARY_HASH) == [Outcome.MISMATCH]


def test_check_serialization(raw_source: bytes) -> None:
    report = verify(read_container(raw_source))
    first = report.checks[0].to_dict()
    assert set(first) == {
        "kind",
        "member",
        "outcome",
        "detail",
        "algorithm",
        "recorded",
        "computed",
        "signature_form",
    }
    assert Outcome.ABSENT.label == "Not signed"
    assert Outcome.MISMATCH.failed and not Outcome.ABSENT.failed
