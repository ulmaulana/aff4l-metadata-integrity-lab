"""Regression tests for the findings of the packages/core review (2026-11-27)."""

import datetime as dt
import io
import sys
import time
import zipfile
from collections.abc import Callable
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from coverage_core.builder import (
    BuildOptions,
    SignatureOptions,
    build_container,
    sample_files,
)
from coverage_core.capability import CapabilityTable, CapabilityTableError
from coverage_core.errors import (
    ContainerRejected,
    MutationError,
    MutationNotApplicable,
    OpenSSLUnavailable,
    RejectionReason,
    SigningError,
)
from coverage_core.limits import MAX_CAPTURED_OUTPUT
from coverage_core.mutations import (
    MutationId,
    MutationRequest,
    applicable,
    apply,
    mutate,
    prepare,
)
from coverage_core.pki import (
    MAX_SIGNATURE_BYTES,
    KeyType,
    SigningMaterial,
    detect_form,
    generate_test_chain,
    verify_cms,
)
from coverage_core.process import fresh_workdir, run_process
from coverage_core.profile import Profile
from coverage_core.spec import (
    CERTIFICATE_FILE,
    HASH_FILE,
    NAMED_CERTIFICATE,
    NAMED_SIGNATURE,
    PRIMARY_METADATA,
    SIGNATURE_FILE,
    HashAlgorithm,
    SignatureForm,
)
from coverage_core.turtle import parse
from coverage_core.verifier import CheckKind, Outcome, VerificationPolicy, verify
from coverage_core.zipio import STORED, Container, Member, read_container, write_container

SHA256_RAW = Profile(HashAlgorithm.SHA256, SignatureForm.RAW)
SHA256_CMS = Profile(HashAlgorithm.SHA256, SignatureForm.CMS)


def _outcomes(container: Container, kind: CheckKind) -> list[Outcome]:
    return [c.outcome for c in verify(container).checks if c.kind is kind]


# --- 1. quadratic PEM parsing -------------------------------------------------------------


def test_signature_without_end_line_is_parsed_quickly(raw_source: bytes) -> None:
    hostile = b"-----BEGIN SIGNATURE-----\n" * 2000  # 52 KB, below the size cap
    started = time.monotonic()
    assert detect_form(hostile) is None
    assert time.monotonic() - started < 1.0


def test_oversized_signature_is_invalid_without_parsing(raw_source: bytes) -> None:
    container = read_container(raw_source).replace_data(
        SIGNATURE_FILE, b"A" * (MAX_SIGNATURE_BYTES + 1)
    )
    report = verify(container)
    signature = next(c for c in report.checks if c.kind is CheckKind.SIGNATURE)
    assert signature.outcome is Outcome.INVALID
    assert "larger than" in signature.detail


# --- 2. Turtle size limit for imported stores ---------------------------------------------


def test_oversized_imported_store_is_refused(raw_source: bytes) -> None:
    container = read_container(raw_source)
    primary = container.data(PRIMARY_METADATA)
    assert primary is not None
    # Point the import at a member whose name escapes the name-based limit.
    renamed = primary.replace(b"/information.turtle.2>", b"/meta.ttl>")
    big = b"# padding\n" * 120_000
    members = [m for m in container if m.name not in {PRIMARY_METADATA, "information.turtle.2"}]
    mutated = Container.of([Member(PRIMARY_METADATA, renamed), Member("meta.ttl", big), *members])
    report = verify(mutated)
    assert not report.valid
    assert any(
        c.kind is CheckKind.STRUCTURE and "Turtle store limit" in c.detail for c in report.checks
    )


# --- 3 and 9. corrupt Deflate data and lying size headers ---------------------------------


def _deflated(name: str, data: bytes) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(name, data, compress_type=zipfile.ZIP_DEFLATED)
    return buffer.getvalue()


def test_corrupt_deflate_stream_is_rejected() -> None:
    data = bytearray(_deflated("a.txt", b"some text that compresses " * 3))
    start = 30 + len("a.txt")
    data[start] = 0xFF  # invalid block type
    with pytest.raises(ContainerRejected) as error:
        read_container(bytes(data))
    assert error.value.reason is RejectionReason.CORRUPT_MEMBER


def test_lying_uncompressed_size_is_rejected() -> None:
    payload = bytes(range(256)) * 3
    data = bytearray(_deflated("a.bin", payload))
    central = data.rfind(b"PK\x01\x02")
    # Declare 50 bytes in the central directory while the stream holds 768.
    data[central + 24 : central + 28] = (50).to_bytes(4, "little")
    with pytest.raises(ContainerRejected) as error:
        read_container(bytes(data))
    assert error.value.reason is RejectionReason.CORRUPT_MEMBER


def test_mismatched_local_name_is_rejected() -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("a.txt", b"x", compress_type=STORED)
    data = bytearray(buffer.getvalue())
    data[30] = ord("b")  # local header name
    with pytest.raises(ContainerRejected) as error:
        read_container(bytes(data))
    assert error.value.reason is RejectionReason.CORRUPT_MEMBER


# --- 4. M7 and M9 stay inside their elements; F5 against an independent oracle ------------


def _allowed(mutation: MutationId, name: str, secondary: set[str], evidence: set[str]) -> bool:
    """What the PRD F5 catalog allows each mutation to touch, written independently."""
    match mutation:
        case MutationId.M1:
            return name == PRIMARY_METADATA
        case MutationId.M2:
            return name in {PRIMARY_METADATA, HASH_FILE}
        case MutationId.M3:
            return name in secondary
        case MutationId.M4:
            return name in secondary or name == PRIMARY_METADATA
        case MutationId.M5 | MutationId.M6 | MutationId.M10:
            return name == HASH_FILE
        case MutationId.M7 | MutationId.M8:
            return name == SIGNATURE_FILE or NAMED_SIGNATURE.match(name) is not None
        case MutationId.M9:
            return name == CERTIFICATE_FILE or NAMED_CERTIFICATE.match(name) is not None
        case MutationId.M11:
            return name in evidence
        case MutationId.M12:
            return False


@pytest.mark.parametrize("mutation", list(MutationId))
def test_changes_stay_inside_catalog_elements(mutation: MutationId, raw_source: bytes) -> None:
    source = read_container(raw_source)
    evidence = {name for name in source.names if name.startswith("aff4://")}
    result = mutate(MutationRequest(mutation, SHA256_RAW), raw_source)
    for name in result.changed_members:
        assert _allowed(mutation, name, {"information.turtle.2"}, evidence), name
    if mutation is not MutationId.M12:
        assert result.changed_members


@pytest.mark.parametrize(
    ("mutation", "member"),
    [
        (MutationId.M7, PRIMARY_METADATA),
        (MutationId.M7, HASH_FILE),
        (MutationId.M8, PRIMARY_METADATA),
        (MutationId.M9, PRIMARY_METADATA),
        (MutationId.M9, "information.turtle.2"),
    ],
)
def test_signature_mutations_refuse_other_members(
    mutation: MutationId, member: str, raw_source: bytes
) -> None:
    with pytest.raises(MutationError):
        prepare(MutationRequest(mutation, SHA256_RAW, member=member), raw_source)


# --- 5. M2 needs a signature --------------------------------------------------------------


def test_m2_is_not_applicable_on_unsigned_sources(unsigned_source: bytes) -> None:
    with pytest.raises(MutationNotApplicable):
        prepare(MutationRequest(MutationId.M2, SHA256_CMS), unsigned_source)
    assert applicable(unsigned_source, SHA256_CMS)[MutationId.M2] is not None


# --- 7. malformed PEM and missing OpenSSL -------------------------------------------------


def test_malformed_pem_is_an_unrecognized_form(raw_source: bytes) -> None:
    bad = b"-----BEGIN SIGNATURE-----\n!!!!\n-----END SIGNATURE-----\n"
    assert detect_form(bad) is None
    container = read_container(raw_source).replace_data(SIGNATURE_FILE, bad)
    assert _outcomes(container, CheckKind.SIGNATURE) == [Outcome.INVALID]


def test_missing_openssl_is_reported(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("COVERAGE_OPENSSL", str(tmp_path / "no-such-openssl.exe"))
    with pytest.raises(OpenSSLUnavailable):
        verify_cms(tmp_path, b"data", b"sig", [])


# --- 8. M5 edits the profile algorithm ----------------------------------------------------


def test_m5_algorithm_must_match_profile(raw_source: bytes) -> None:
    with pytest.raises(MutationError):
        prepare(
            MutationRequest(MutationId.M5, SHA256_RAW, algorithm=HashAlgorithm.SHA512),
            raw_source,
        )


# --- 10. captured output stays within 64 KiB ----------------------------------------------


def test_invalid_utf8_output_stays_within_limit() -> None:
    script = f"import sys; sys.stdout.buffer.write(b'\\xff' * {MAX_CAPTURED_OUTPUT})"
    with fresh_workdir() as workdir:
        record = run_process([sys.executable, "-c", script], workdir=workdir)
    assert len(record.output.encode("utf-8")) <= MAX_CAPTURED_OUTPUT
    assert record.output_truncated


# --- 11. builder output always verifies ---------------------------------------------------


@pytest.mark.parametrize(
    "created",
    [
        dt.datetime(2015, 6, 1, tzinfo=dt.UTC),
        dt.datetime.now(dt.UTC) + dt.timedelta(days=3),
    ],
)
def test_container_built_at_any_time_verifies(created: dt.datetime) -> None:
    result = build_container(
        BuildOptions(
            files=sample_files(),
            signature=SignatureOptions(SignatureForm.RAW, key_type=KeyType.ECDSA_P256),
            created=created,
        )
    )
    assert verify(read_container(result.data)).valid


def _weak_material() -> SigningMaterial:
    """A leaf issued by a root whose RSA key is only 1024 bits."""
    # A deliberately weak key: the test checks that it is refused.
    root_key = rsa.generate_private_key(public_exponent=65537, key_size=1024)  # noqa: S505
    leaf_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    root_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "weak test root")])
    leaf_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "weak test signer")])
    now = dt.datetime.now(dt.UTC)

    def issue(subject: x509.Name, key: rsa.RSAPublicKey, ca: bool) -> x509.Certificate:
        return (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(root_name)
            .public_key(key)
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(days=1))
            .not_valid_after(now + dt.timedelta(days=30))
            .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
            .sign(root_key, hashes.SHA256())
        )

    root = issue(root_name, root_key.public_key(), ca=True)
    leaf = issue(leaf_name, leaf_key.public_key(), ca=False)
    return SigningMaterial(key=leaf_key, chain=(leaf, root))


def test_uploaded_chain_that_does_not_validate_is_refused() -> None:
    with pytest.raises(SigningError, match="not valid"):
        build_container(
            BuildOptions(
                files=sample_files(),
                signature=SignatureOptions(SignatureForm.RAW, material=_weak_material()),
            )
        )
    expired = generate_test_chain(
        KeyType.ECDSA_P256,
        "Expired",
        dt.datetime(2020, 1, 1, tzinfo=dt.UTC),
        dt.datetime(2021, 1, 1, tzinfo=dt.UTC),
    )
    with pytest.raises(SigningError):
        build_container(
            BuildOptions(
                files=sample_files(),
                signature=SignatureOptions(SignatureForm.RAW, material=expired),
            )
        )
    assert expired.key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )


# --- 12 and 13. edit values and tokenizer edges -------------------------------------------


def test_lone_surrogate_value_is_refused(raw_source: bytes) -> None:
    with pytest.raises(MutationError):
        prepare(MutationRequest(MutationId.M1, SHA256_RAW, new_value="bad \ud800"), raw_source)


def test_long_string_ending_with_quote_tokenizes() -> None:
    fields = parse('<s> <p> """ends with a quote"""" .\n').fields()
    assert fields[0].value == 'ends with a quote"'


def test_applicable_reports_broken_turtle(raw_source: bytes) -> None:
    container = read_container(raw_source).replace_data(HASH_FILE, b'<s> <p> "unterminated')
    reasons = applicable(write_container(container), SHA256_RAW)
    assert reasons[MutationId.M5] is not None
    assert reasons[MutationId.M1] is None


# --- review suspicions ----------------------------------------------------------------------


def test_baseline_uses_the_normalizing_writer(
    raw_source: bytes, make_container: Callable[..., bytes]
) -> None:
    assert mutate(MutationRequest(MutationId.M12, SHA256_RAW), raw_source).data == raw_source
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for member in read_container(raw_source):
            archive.writestr(
                member.name, member.data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=1
            )
    uploaded = buffer.getvalue()
    recipe = prepare(MutationRequest(MutationId.M12, SHA256_RAW), uploaded)
    baseline = apply(recipe, uploaded)
    m1 = apply(prepare(MutationRequest(MutationId.M1, SHA256_RAW), uploaded), uploaded)
    assert baseline.data != uploaded
    assert [m.date_time for m in read_container(baseline.data)] == [
        m.date_time for m in read_container(m1.data)
    ]


def test_capability_confirmed_must_be_boolean() -> None:
    table = """
verifier = "x"
display_name = "X"
version = "1"
mode = "manual"
confirmed = "false"
source = "docs/x.md"
[protections]
"primary_hash.sha256" = "unknown"
"primary_hash.sha512" = "unknown"
"secondary_hash.sha256" = "unknown"
"secondary_hash.sha512" = "unknown"
"signature.cms" = "unknown"
"signature.raw" = "unknown"
"stream_hash" = "unknown"
"""
    with pytest.raises(CapabilityTableError):
        CapabilityTable.from_toml(table)


# --- verifier-level coverage the review asked for -----------------------------------------


@pytest.mark.openssl
def test_cms_primary_edits_are_rejected(cms_source: bytes) -> None:
    for mutation in (MutationId.M1, MutationId.M2):
        container = mutate(MutationRequest(mutation, SHA256_CMS), cms_source).container
        assert _outcomes(container, CheckKind.SIGNATURE) == [Outcome.INVALID]
        assert not verify(container).valid


def test_m4_and_m5_are_rejected(raw_source: bytes) -> None:
    m4 = mutate(MutationRequest(MutationId.M4, SHA256_RAW), raw_source).container
    assert _outcomes(m4, CheckKind.SECONDARY_HASH) == [Outcome.MATCH, Outcome.MATCH]
    assert Outcome.MISMATCH in _outcomes(m4, CheckKind.PRIMARY_HASH)
    m5 = mutate(MutationRequest(MutationId.M5, SHA256_RAW), raw_source).container
    assert _outcomes(m5, CheckKind.PRIMARY_HASH) == [Outcome.MISMATCH, Outcome.MATCH]


def test_raw_chain_replacement_is_rejected(raw_source: bytes) -> None:
    m9 = mutate(MutationRequest(MutationId.M9, SHA256_RAW), raw_source).container
    # The raw signature is checked with the leaf of the replacement chain, so both fail.
    assert _outcomes(m9, CheckKind.SIGNATURE) == [Outcome.INVALID]
    assert not verify(m9, VerificationPolicy()).valid
