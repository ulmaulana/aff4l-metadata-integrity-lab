"""X.509 material for container signing (draft section 10.2).

Test certificate chains are generated per container. Private keys, generated or
uploaded, live only in memory for the duration of one signing operation.
"""

import base64
import binascii
import datetime as dt
import re
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.hazmat.primitives.serialization import pkcs7
from cryptography.x509.oid import NameOID
from cryptography.x509.verification import (
    Criticality,
    ExtensionPolicy,
    PolicyBuilder,
    Store,
    VerificationError,
)

from coverage_core.errors import OpenSSLUnavailable, SigningError
from coverage_core.openssl import openssl_binary
from coverage_core.process import CommandRecord, run_process
from coverage_core.spec import SignatureForm

type PrivateKey = rsa.RSAPrivateKey | ec.EllipticCurvePrivateKey

RAW_SIGNATURE_LABEL = "SIGNATURE"
CMS_LABELS = frozenset({"PKCS7", "CMS"})
RAW_RSA_SCHEME = "RSASSA-PKCS1-v1_5 with SHA-256"
RAW_ECDSA_SCHEME = "ECDSA with SHA-256 (DER signature)"
TEST_ORGANIZATION = "AFF4-L Coverage Lab test certificate, not for evidence"

# Signatures larger than this are not parsed at all. A PEM signature with an
# embedded chain is a few kilobytes.
MAX_SIGNATURE_BYTES = 64 * 1024

# The body class cannot contain "-", so matching is linear in the input size.
_PEM_BLOCK = re.compile(
    rb"-----BEGIN (?P<label>[A-Z0-9 ]{1,40})-----\r?\n"
    rb"(?P<body>[A-Za-z0-9+/=\r\n\t ]*)"
    rb"-----END (?P=label)-----"
)


class KeyType(StrEnum):
    RSA_2048 = "rsa-2048"
    ECDSA_P256 = "ecdsa-p256"


@dataclass(frozen=True, slots=True)
class SigningMaterial:
    """A signing key and its chain, leaf first, then intermediates, then the root."""

    key: PrivateKey
    chain: tuple[x509.Certificate, ...]

    @property
    def leaf(self) -> x509.Certificate:
        return self.chain[0]

    def chain_pem(self) -> bytes:
        return certificates_pem(self.chain)


def certificates_pem(certificates: Sequence[x509.Certificate]) -> bytes:
    return b"".join(cert.public_bytes(serialization.Encoding.PEM) for cert in certificates)


def generate_key(key_type: KeyType) -> PrivateKey:
    if key_type is KeyType.RSA_2048:
        return rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return ec.generate_private_key(ec.SECP256R1())


def _name(common_name: str) -> x509.Name:
    return x509.Name(
        [
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, TEST_ORGANIZATION),
            x509.NameAttribute(NameOID.COMMON_NAME, common_name),
        ]
    )


def _certificate(
    *,
    subject: x509.Name,
    issuer: x509.Name,
    public_key: rsa.RSAPublicKey | ec.EllipticCurvePublicKey,
    issuer_key: PrivateKey,
    ca: bool,
    path_length: int | None,
    valid_from: dt.datetime,
    valid_until: dt.datetime,
) -> x509.Certificate:
    builder = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(public_key)
        .serial_number(x509.random_serial_number())
        .not_valid_before(valid_from)
        .not_valid_after(valid_until)
        .add_extension(x509.BasicConstraints(ca=ca, path_length=path_length), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=not ca,
                content_commitment=not ca,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=ca,
                crl_sign=ca,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(public_key), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(issuer_key.public_key()),
            critical=False,
        )
    )
    return builder.sign(issuer_key, hashes.SHA256())


def generate_test_chain(
    key_type: KeyType,
    label: str,
    valid_from: dt.datetime,
    valid_until: dt.datetime | None = None,
) -> SigningMaterial:
    """A root, an intermediate and a leaf certificate, labeled as test material.

    Valid from valid_from until valid_until, by default ten years later.
    """
    until = valid_until or valid_from + dt.timedelta(days=3650)
    root_key = generate_key(key_type)
    intermediate_key = generate_key(key_type)
    leaf_key = generate_key(key_type)
    root_name = _name(f"{label} test root")
    intermediate_name = _name(f"{label} test intermediate")
    root = _certificate(
        subject=root_name,
        issuer=root_name,
        public_key=root_key.public_key(),
        issuer_key=root_key,
        ca=True,
        path_length=1,
        valid_from=valid_from,
        valid_until=until,
    )
    intermediate = _certificate(
        subject=intermediate_name,
        issuer=root_name,
        public_key=intermediate_key.public_key(),
        issuer_key=root_key,
        ca=True,
        path_length=0,
        valid_from=valid_from,
        valid_until=until,
    )
    leaf = _certificate(
        subject=_name(f"{label} test signer"),
        issuer=intermediate_name,
        public_key=leaf_key.public_key(),
        issuer_key=intermediate_key,
        ca=False,
        path_length=None,
        valid_from=valid_from,
        valid_until=until,
    )
    return SigningMaterial(key=leaf_key, chain=(leaf, intermediate, root))


def load_certificates(data: bytes) -> list[x509.Certificate]:
    """Every certificate in a PEM bundle, in file order. Raises ValueError if there is none."""
    certificates = x509.load_pem_x509_certificates(data)
    if not certificates:
        raise ValueError("no certificate in PEM data")
    return certificates


def load_signing_material(
    chain_pem: bytes, key_pem: bytes, password: bytes | None = None
) -> SigningMaterial:
    """Signing material from an uploaded PEM chain and private key.

    The leaf is the certificate whose public key matches the private key; the
    other certificates keep their order.
    """
    try:
        certificates = load_certificates(chain_pem)
        key = serialization.load_pem_private_key(key_pem, password=password)
    except (ValueError, TypeError) as error:
        raise SigningError(f"cannot load signing material: {error}") from error
    if not isinstance(key, rsa.RSAPrivateKey | ec.EllipticCurvePrivateKey):
        raise SigningError("only RSA and ECDSA keys are supported")
    public = _public_der(key)
    leaves = [cert for cert in certificates if _public_der(cert) == public]
    if not leaves:
        raise SigningError("no certificate in the chain matches the private key")
    leaf = leaves[0]
    rest = tuple(cert for cert in certificates if cert is not leaf)
    return SigningMaterial(key=key, chain=(leaf, *rest))


def _public_der(item: PrivateKey | x509.Certificate) -> bytes:
    public = item.public_key()
    return public.public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )


def sign(form: SignatureForm, data: bytes, material: SigningMaterial) -> bytes:
    """A PEM signature of data in the requested form."""
    if form is SignatureForm.CMS:
        return (
            pkcs7.PKCS7SignatureBuilder()
            .set_data(data)
            .add_signer(material.leaf, material.key, hashes.SHA256())
            .sign(
                serialization.Encoding.PEM,
                [pkcs7.PKCS7Options.DetachedSignature, pkcs7.PKCS7Options.Binary],
            )
        )
    key = material.key
    if isinstance(key, rsa.RSAPrivateKey):
        signature = key.sign(data, padding.PKCS1v15(), hashes.SHA256())
    else:
        signature = key.sign(data, ec.ECDSA(hashes.SHA256(), deterministic_signing=True))
    return pem_encode(RAW_SIGNATURE_LABEL, signature)


def pem_encode(label: str, der: bytes) -> bytes:
    body = base64.encodebytes(der).replace(b"\n", b"")
    lines = [body[i : i + 64] for i in range(0, len(body), 64)]
    return (
        f"-----BEGIN {label}-----\n".encode()
        + b"\n".join(lines)
        + f"\n-----END {label}-----\n".encode()
    )


def pem_blocks(data: bytes) -> list[tuple[str, bytes]]:
    """Every well-formed PEM block; a block whose body is not valid base64 is skipped."""
    if len(data) > MAX_SIGNATURE_BYTES:
        return []
    blocks = []
    for match in _PEM_BLOCK.finditer(data):
        body = b"".join(match.group("body").split())
        try:
            der = base64.b64decode(body, validate=True)
        except binascii.Error:
            continue
        blocks.append((match.group("label").decode("ascii"), der))
    return blocks


def detect_form(signature: bytes) -> SignatureForm | None:
    """The signature form from its PEM label, or None when it is not recognized.

    A signature above MAX_SIGNATURE_BYTES, or with a body that is not valid
    base64, is not recognized.
    """
    blocks = pem_blocks(signature)
    if len(blocks) != 1:
        return None
    label = blocks[0][0]
    if label in CMS_LABELS:
        return SignatureForm.CMS
    if label == RAW_SIGNATURE_LABEL:
        return SignatureForm.RAW
    return None


def raw_scheme(certificate: x509.Certificate) -> str:
    return (
        RAW_RSA_SCHEME
        if isinstance(certificate.public_key(), rsa.RSAPublicKey)
        else RAW_ECDSA_SCHEME
    )


def verify_raw(data: bytes, signature: bytes, certificate: x509.Certificate) -> bool:
    """True when the raw PEM signature verifies with the certificate's public key."""
    blocks = pem_blocks(signature)
    if len(blocks) != 1 or blocks[0][0] != RAW_SIGNATURE_LABEL:
        return False
    der = blocks[0][1]
    public = certificate.public_key()
    try:
        if isinstance(public, rsa.RSAPublicKey):
            public.verify(der, data, padding.PKCS1v15(), hashes.SHA256())
        elif isinstance(public, ec.EllipticCurvePublicKey):
            public.verify(der, data, ec.ECDSA(hashes.SHA256()))
        else:
            return False
    except InvalidSignature:
        return False
    return True


def end_entity(certificates: Sequence[x509.Certificate]) -> x509.Certificate | None:
    """The first certificate that is not a CA, else the first certificate."""
    for cert in certificates:
        try:
            constraints = cert.extensions.get_extension_for_class(x509.BasicConstraints).value
        except x509.ExtensionNotFound:
            return cert
        except ValueError:
            continue  # malformed extensions: not a usable end-entity certificate
        if not constraints.ca:
            return cert
    return certificates[0] if certificates else None


def _is_self_signed(cert: x509.Certificate) -> bool:
    if cert.subject != cert.issuer:
        return False
    try:
        cert.verify_directly_issued_by(cert)
    except (ValueError, TypeError, InvalidSignature):
        return False
    return True


@dataclass(frozen=True, slots=True)
class ChainResult:
    valid: bool
    detail: str
    root_fingerprint: str | None = None


def verify_chain(
    signer: x509.Certificate, bundle: Sequence[x509.Certificate], at: dt.datetime
) -> ChainResult:
    """Validate signer up to a self-signed root found in the bundle.

    The bundle is the container's information.turtle.cer. The root it contains
    is the trust anchor, so this checks that the chain is complete and
    internally consistent, not that the root is trusted by anyone else.
    """
    roots = [cert for cert in bundle if _is_self_signed(cert)]
    if not roots:
        return ChainResult(False, "the certificate chain has no self-signed root")
    intermediates = [cert for cert in bundle if cert not in roots and cert != signer]
    ca_policy = ExtensionPolicy.permit_all().require_present(
        x509.BasicConstraints, Criticality.AGNOSTIC, None
    )
    verifier = (
        PolicyBuilder()
        .store(Store(roots))
        .time(at)
        .max_chain_depth(8)
        .extension_policies(ca_policy=ca_policy, ee_policy=ExtensionPolicy.permit_all())
        .build_client_verifier()
    )
    try:
        verified = verifier.verify(signer, intermediates)
    except VerificationError as error:
        return ChainResult(False, f"chain validation failed: {error}")
    root = verified.chain[-1]
    return ChainResult(True, "signer chains to the root in the container", fingerprint(root))


def fingerprint(cert: x509.Certificate) -> str:
    return cert.fingerprint(hashes.SHA256()).hex()


@dataclass(frozen=True, slots=True)
class CmsResult:
    valid: bool
    command: CommandRecord
    signers: list[x509.Certificate]


def verify_cms(
    workdir: Path,
    data: bytes,
    signature: bytes,
    certificates: Sequence[x509.Certificate],
    *,
    sandbox_prefix: Sequence[str] = (),
) -> CmsResult:
    """Check a detached CMS signature with `openssl cms -verify -noverify`.

    -noverify limits OpenSSL to the signature itself; the signer chain is
    validated separately with verify_chain, because `openssl cms` in OpenSSL
    3.0 cannot take untrusted intermediates.
    """
    content_path = workdir / "content.bin"
    signature_path = workdir / "signature.pem"
    signer_path = workdir / "signer.pem"
    output_path = workdir / "content.out"
    content_path.write_bytes(data)
    signature_path.write_bytes(signature)
    argv = [
        openssl_binary(),
        "cms",
        "-verify",
        "-binary",
        "-inform",
        "PEM",
        "-in",
        str(signature_path),
        "-content",
        str(content_path),
        "-noverify",
        "-signer",
        str(signer_path),
        "-out",
        str(output_path),
    ]
    if certificates:
        chain_path = workdir / "certfile.pem"
        chain_path.write_bytes(certificates_pem(certificates))
        argv[-2:-2] = ["-certfile", str(chain_path)]
    try:
        command = run_process(argv, workdir=workdir, sandbox_prefix=sandbox_prefix)
    except OSError as error:
        raise OpenSSLUnavailable(f"cannot start {argv[0]}: {error}") from error
    signers: list[x509.Certificate] = []
    if command.exit_code == 0 and signer_path.exists():
        try:
            signers = load_certificates(signer_path.read_bytes())
        except ValueError:
            signers = []
    return CmsResult(valid=command.exit_code == 0, command=command, signers=signers)
