import datetime as dt
from pathlib import Path

import pytest

from coverage_core.pki import (
    RAW_ECDSA_SCHEME,
    RAW_RSA_SCHEME,
    KeyType,
    SigningMaterial,
    certificates_pem,
    detect_form,
    end_entity,
    fingerprint,
    generate_test_chain,
    load_certificates,
    pem_blocks,
    pem_encode,
    raw_scheme,
    sign,
    verify_chain,
    verify_cms,
    verify_raw,
)
from coverage_core.spec import SignatureForm

NOW = dt.datetime(2026, 11, 27, tzinfo=dt.UTC)
DATA = b"@prefix aff4: <http://aff4.org/Schema#> .\n"


@pytest.fixture(scope="module")
def chain_ec() -> SigningMaterial:
    return generate_test_chain(KeyType.ECDSA_P256, "Test", NOW - dt.timedelta(days=1))


def test_chain_shape_and_validation(chain_ec: SigningMaterial) -> None:
    leaf, intermediate, root = chain_ec.chain
    assert end_entity(chain_ec.chain) == leaf
    result = verify_chain(leaf, chain_ec.chain, NOW)
    assert result.valid
    assert result.root_fingerprint == fingerprint(root)
    assert "not for evidence" in leaf.subject.rfc4514_string()
    assert intermediate.issuer == root.subject


def test_chain_against_another_root_is_invalid(chain_ec: SigningMaterial) -> None:
    other = generate_test_chain(KeyType.ECDSA_P256, "Other", NOW - dt.timedelta(days=1))
    assert not verify_chain(chain_ec.leaf, other.chain, NOW).valid


def test_chain_without_root_is_invalid(chain_ec: SigningMaterial) -> None:
    result = verify_chain(chain_ec.leaf, chain_ec.chain[:2], NOW)
    assert not result.valid
    assert "no self-signed root" in result.detail


def test_chain_outside_validity_is_invalid(chain_ec: SigningMaterial) -> None:
    assert not verify_chain(chain_ec.leaf, chain_ec.chain, NOW + dt.timedelta(days=4000)).valid


@pytest.mark.parametrize("key_type", list(KeyType))
def test_raw_signatures(key_type: KeyType) -> None:
    material = generate_test_chain(key_type, "Raw", NOW - dt.timedelta(days=1))
    signature = sign(SignatureForm.RAW, DATA, material)
    assert detect_form(signature) is SignatureForm.RAW
    assert verify_raw(DATA, signature, material.leaf)
    assert not verify_raw(DATA + b"x", signature, material.leaf)
    expected = RAW_RSA_SCHEME if key_type is KeyType.RSA_2048 else RAW_ECDSA_SCHEME
    assert raw_scheme(material.leaf) == expected


def test_raw_ecdsa_is_deterministic(chain_ec: SigningMaterial) -> None:
    assert sign(SignatureForm.RAW, DATA, chain_ec) == sign(SignatureForm.RAW, DATA, chain_ec)


def test_detect_form() -> None:
    assert detect_form(pem_encode("PKCS7", b"x")) is SignatureForm.CMS
    assert detect_form(pem_encode("CMS", b"x")) is SignatureForm.CMS
    assert detect_form(pem_encode("CERTIFICATE", b"x")) is None
    assert detect_form(b"no pem here") is None
    assert detect_form(pem_encode("SIGNATURE", b"x") * 2) is None


def test_pem_round_trip() -> None:
    der = bytes(range(200))
    assert pem_blocks(pem_encode("SIGNATURE", der)) == [("SIGNATURE", der)]


def test_certificates_round_trip(chain_ec: SigningMaterial) -> None:
    assert load_certificates(certificates_pem(chain_ec.chain)) == list(chain_ec.chain)
    with pytest.raises(ValueError):
        load_certificates(b"")


@pytest.mark.openssl
@pytest.mark.parametrize("key_type", list(KeyType))
def test_cms_signature_verifies_with_openssl(key_type: KeyType, tmp_path: Path) -> None:
    material = generate_test_chain(key_type, "Cms", NOW - dt.timedelta(days=1))
    signature = sign(SignatureForm.CMS, DATA, material)
    assert signature.startswith(b"-----BEGIN PKCS7-----")
    result = verify_cms(tmp_path, DATA, signature, list(material.chain))
    assert result.valid
    assert result.signers == [material.leaf]
    assert result.command.argv[1:3] == ("cms", "-verify")
    tampered = verify_cms(tmp_path, DATA + b"x", signature, list(material.chain))
    assert not tampered.valid
