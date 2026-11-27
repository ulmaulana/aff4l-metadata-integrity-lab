import base64
import datetime as dt
import itertools

import pytest
import rdflib

from coverage_core.builder import (
    BuildOptions,
    EvidenceFile,
    SignatureOptions,
    build_container,
    hash_file_text,
    normalize_name,
    sample_files,
)
from coverage_core.errors import ContainerRejected, SigningError
from coverage_core.limits import ContainerLimits
from coverage_core.pki import KeyType, generate_test_chain, load_signing_material
from coverage_core.spec import (
    CERTIFICATE_FILE,
    DEFAULT_SECONDARY,
    HASH_FILE,
    PRIMARY_METADATA,
    SIGNATURE_FILE,
    VERSION_FILE,
    HashAlgorithm,
    SignatureForm,
)
from coverage_core.verifier import VerificationPolicy, verify
from coverage_core.zipio import read_container

CREATED = dt.datetime(2026, 11, 20, 8, 0, 0, tzinfo=dt.UTC)
ALGORITHM_SETS = [
    (HashAlgorithm.SHA256,),
    (HashAlgorithm.SHA512,),
    (HashAlgorithm.SHA256, HashAlgorithm.SHA512),
]
SIGNATURES = [None, SignatureForm.CMS, SignatureForm.RAW]


@pytest.mark.openssl
@pytest.mark.parametrize(
    ("secondary", "algorithms", "form"),
    list(itertools.product([True, False], ALGORITHM_SETS, SIGNATURES)),
)
def test_every_option_combination_is_valid(
    secondary: bool, algorithms: tuple[HashAlgorithm, ...], form: SignatureForm | None
) -> None:
    """PRD F2 acceptance: the reference verifier accepts every built container."""
    signature = None if form is None else SignatureOptions(form, key_type=KeyType.ECDSA_P256)
    result = build_container(
        BuildOptions(
            files=sample_files(),
            secondary=secondary,
            hash_algorithms=algorithms,
            signature=signature,
            created=CREATED,
        )
    )
    report = verify(
        read_container(result.data),
        VerificationPolicy(required_algorithms=frozenset(algorithms)),
    )
    assert report.valid, [c for c in report.checks if c.outcome.failed]
    assert (DEFAULT_SECONDARY in result.container) is secondary
    assert (SIGNATURE_FILE in result.container) is (form is not None)


@pytest.mark.openssl
def test_rsa_keys_are_valid_in_both_forms() -> None:
    for form in SignatureForm:
        result = build_container(
            BuildOptions(
                files=sample_files(),
                signature=SignatureOptions(form, key_type=KeyType.RSA_2048),
                created=CREATED,
            )
        )
        assert verify(read_container(result.data)).valid


def test_unsigned_build_is_deterministic_for_a_seed() -> None:
    options = BuildOptions(files=sample_files(), signature=None, created=CREATED, seed="fixed")
    first = build_container(options)
    second = build_container(options)
    assert first.data == second.data
    assert first.digest == second.digest
    other = build_container(
        BuildOptions(files=sample_files(), signature=None, created=CREATED, seed="other")
    )
    assert other.volume_arn != first.volume_arn


def test_members_and_version_file() -> None:
    result = build_container(BuildOptions(files=sample_files(), created=CREATED))
    names = result.container.names
    assert names[:7] == [
        VERSION_FILE,
        "container.description",
        PRIMARY_METADATA,
        DEFAULT_SECONDARY,
        HASH_FILE,
        SIGNATURE_FILE,
        CERTIFICATE_FILE,
    ]
    assert all(name.startswith("aff4://") for name in names[7:])
    assert result.container.data(VERSION_FILE) == (
        b"major=2\nminor=1\ntool=AFF4-L Coverage Lab 1.0.0\n"
    )
    assert result.container.data("container.description") == result.volume_arn.encode()
    assert result.summary()["signature_form"] == "cms"
    assert result.signer_generated


def test_metadata_parses_and_imports_secondary() -> None:
    result = build_container(BuildOptions(files=sample_files(), signature=None, created=CREATED))
    primary = rdflib.Graph().parse(data=result.container.data(PRIMARY_METADATA), format="turtle")
    imports = list(primary.objects(None, rdflib.URIRef("http://aff4.org/Schema/2022/#imports")))
    assert imports == [rdflib.URIRef(f"{result.volume_arn}/{DEFAULT_SECONDARY}")]
    hashes = rdflib.Graph().parse(data=result.container.data(HASH_FILE), format="turtle")
    assert len(list(hashes)) == 2


def test_hash_file_text_records_each_algorithm() -> None:
    text = hash_file_text("aff4://v", b"data", [HashAlgorithm.SHA512])
    assert "<aff4://v/information.turtle>" in text
    assert "^^aff4:SHA512" in text
    assert "SHA256" not in text


def test_uploaded_signing_material_is_used() -> None:
    material = generate_test_chain(KeyType.ECDSA_P256, "Uploaded", CREATED)
    from cryptography.hazmat.primitives import serialization

    key_pem = material.key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    loaded = load_signing_material(material.chain_pem(), key_pem)
    result = build_container(
        BuildOptions(
            files=sample_files(),
            signature=SignatureOptions(SignatureForm.RAW, material=loaded),
            created=CREATED,
        )
    )
    assert result.container.data(CERTIFICATE_FILE) == material.chain_pem()
    assert not result.signer_generated
    assert verify(read_container(result.data)).valid


def test_signing_material_must_match_key() -> None:
    one = generate_test_chain(KeyType.ECDSA_P256, "One", CREATED)
    two = generate_test_chain(KeyType.ECDSA_P256, "Two", CREATED)
    from cryptography.hazmat.primitives import serialization

    key_pem = two.key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    with pytest.raises(SigningError):
        load_signing_material(one.chain_pem(), key_pem)
    with pytest.raises(SigningError):
        load_signing_material(b"not pem", key_pem)


def test_names_with_control_characters_are_normalized() -> None:
    assert normalize_name(b"plain.txt") == ("plain.txt", None)
    stored, raw = normalize_name(b"\t\rmalware.exe\x08\x08\x08txt")
    assert stored == "%09%0Dmalware.exe%08%08%08txt"
    assert raw is not None
    assert base64.b64decode(raw) == b"\t\rmalware.exe\x08\x08\x08txt"
    assert normalize_name(b"100%\xff")[0] == "100%25%FF"


def test_control_character_file_name_is_recorded_raw() -> None:
    files = (EvidenceFile("a\tb.txt", b"data", "/in/a\tb.txt", CREATED),)
    result = build_container(BuildOptions(files=files, signature=None, created=CREATED))
    secondary = result.container.data(DEFAULT_SECONDARY)
    assert secondary is not None
    assert b'aff4:fileName "a%09b.txt"' in secondary
    assert b"aff4:fileNameRaw" in secondary


def test_requires_files_and_algorithms() -> None:
    with pytest.raises(ValueError):
        build_container(BuildOptions(files=()))
    with pytest.raises(ValueError):
        build_container(BuildOptions(files=sample_files(), hash_algorithms=()))


def test_output_is_checked_against_limits() -> None:
    with pytest.raises(ContainerRejected):
        build_container(
            BuildOptions(files=sample_files(), signature=None, created=CREATED),
            ContainerLimits(max_container_bytes=100),
        )


def test_sample_files_are_labeled_demonstration_data() -> None:
    files = sample_files()
    assert [f.name for f in files] == ["case-notes.txt", "inventory.csv", "readme.md"]
    assert b"DEMONSTRATION DATA" in files[0].data
