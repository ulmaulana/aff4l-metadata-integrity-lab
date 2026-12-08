"""Reference container builder (PRD F2).

Builds AFF4-L v1.0 Alpha containers that follow the draft: primary metadata,
optional secondary metadata linked with aff4l:imports, the metadata integrity
hash file, and an optional signature with its certificate chain.

Turtle is written from fixed templates so every byte is predictable. Resource
names use full IRIs because the draft's own `:/information.turtle` example is
not valid Turtle (docs/adr/0003-aff4l-lexicon.md).
"""

import base64
import datetime as dt
import hashlib
import secrets
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from importlib import resources

from coverage_core import __version__
from coverage_core.digests import compute, container_digest
from coverage_core.errors import SigningError
from coverage_core.limits import DEFAULT_LIMITS, ContainerLimits
from coverage_core.pki import KeyType, SigningMaterial, generate_test_chain, sign, verify_chain
from coverage_core.spec import (
    AFF4,
    AFF4L,
    CERTIFICATE_FILE,
    DEFAULT_SECONDARY,
    DESCRIPTION_FILE,
    HASH_FILE,
    PRIMARY_METADATA,
    SIGNATURE_FILE,
    VERSION_FILE,
    VERSION_MAJOR,
    VERSION_MINOR,
    XSD,
    HashAlgorithm,
    SignatureForm,
)
from coverage_core.turtle import string_literal
from coverage_core.zipio import STORED, Container, Member, read_container, write_container

TOOL_NAME = f"AFF4-L Coverage Lab {__version__}"
SAMPLE_FILES = ("case-notes.txt", "inventory.csv", "readme.md")
SAMPLE_TIMESTAMP = dt.datetime(2026, 11, 1, 9, 0, 0, tzinfo=dt.UTC)

PREFIXES = (
    "@prefix rdf:   <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .\n"
    f"@prefix xsd:   <{XSD}> .\n"
    f"@prefix aff4:  <{AFF4}> .\n"
    f"@prefix aff4l: <{AFF4L}> .\n"
)

_DATATYPE_NAMES = {HashAlgorithm.SHA256: "aff4:SHA256", HashAlgorithm.SHA512: "aff4:SHA512"}


@dataclass(frozen=True, slots=True)
class EvidenceFile:
    """A file to store in the container as an evidence member."""

    name: str
    data: bytes
    original_path: str
    last_written: dt.datetime


@dataclass(frozen=True, slots=True)
class SignatureOptions:
    form: SignatureForm
    material: SigningMaterial | None = None
    key_type: KeyType = KeyType.RSA_2048


@dataclass(frozen=True, slots=True)
class BuildOptions:
    files: tuple[EvidenceFile, ...]
    container_name: str = "reference.aff4l"
    secondary: bool = True
    hash_algorithms: tuple[HashAlgorithm, ...] = (HashAlgorithm.SHA256, HashAlgorithm.SHA512)
    signature: SignatureOptions | None = field(
        default_factory=lambda: SignatureOptions(SignatureForm.CMS)
    )
    created: dt.datetime | None = None
    seed: str | None = None
    # False leaves out information.turtle.hashes (ablation configurations A2 and A6).
    hash_file: bool = True


@dataclass(frozen=True, slots=True)
class BuildResult:
    data: bytes
    container: Container
    volume_arn: str
    digest: str
    seed: str
    created: dt.datetime
    hash_algorithms: tuple[HashAlgorithm, ...]
    secondary: bool
    signature_form: SignatureForm | None
    certificate_chain_pem: bytes | None
    signer_generated: bool
    hash_file: bool = True

    def summary(self) -> dict[str, object]:
        """Build parameters for manifests and the container record."""
        return {
            "volume_arn": self.volume_arn,
            "digest": self.digest,
            "seed": self.seed,
            "created": self.created.isoformat(),
            "hash_algorithms": [a.value for a in self.hash_algorithms],
            "secondary": self.secondary,
            "signature_form": self.signature_form.value if self.signature_form else None,
            "signer_generated": self.signer_generated,
            "tool": TOOL_NAME,
        }


def sample_files() -> tuple[EvidenceFile, ...]:
    """The bundled demonstration files."""
    package = resources.files("coverage_core.samples")
    return tuple(
        EvidenceFile(
            name=name,
            data=package.joinpath(name).read_bytes(),
            original_path=f"/samples/{name}",
            last_written=SAMPLE_TIMESTAMP,
        )
        for name in SAMPLE_FILES
    )


def _arn(seed: str, label: str) -> str:
    raw = hashlib.sha256(f"{seed}:{label}".encode()).digest()[:16]
    return f"aff4://{uuid.UUID(bytes=raw, version=4)}"


def normalize_name(raw: bytes) -> tuple[str, str | None]:
    """File name normalization from draft section 5.

    Returns the stored name and, when the name had to be encoded, the base64
    of the raw bytes for aff4:fileNameRaw / aff4:originalPathNameRaw.
    """
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = None
    if text is not None and not any(byte < 0x20 for byte in raw):
        return text, None
    encoded = "".join(
        f"%{byte:02X}" if byte < 0x20 or byte == 0x25 or byte >= 0x80 else chr(byte) for byte in raw
    )
    return encoded, base64.b64encode(raw).decode("ascii")


def _timestamp(value: dt.datetime) -> str:
    return value.astimezone(dt.UTC).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def _digest_objects(data: bytes, algorithms: Sequence[HashAlgorithm]) -> str:
    return " ,\n        ".join(
        f'"{compute(algorithm, data)}"^^{_DATATYPE_NAMES[algorithm]}' for algorithm in algorithms
    )


def _file_image_block(
    arn: str, volume: str, evidence: EvidenceFile, algorithms: Sequence[HashAlgorithm]
) -> str:
    name, name_raw = normalize_name(evidence.name.encode("utf-8"))
    path, path_raw = normalize_name(evidence.original_path.encode("utf-8"))
    lines = [
        f"<{arn}>",
        "    a aff4:FileImage , aff4:Image , aff4:ZipSegment ;",
        f"    aff4:stored <{volume}> ;",
        f"    aff4:fileName {string_literal(name)} ;",
    ]
    if name_raw is not None:
        lines.append(f'    aff4:fileNameRaw "{name_raw}"^^xsd:base64Binary ;')
    lines.append(f"    aff4:originalPathName {string_literal(path)} ;")
    if path_raw is not None:
        lines.append(f'    aff4:originalPathNameRaw "{path_raw}"^^xsd:base64Binary ;')
    lines += [
        f'    aff4:size "{len(evidence.data)}"^^xsd:long ;',
        f'    aff4:lastWritten "{_timestamp(evidence.last_written)}"^^xsd:dateTime ;',
        f"    aff4:hash {_digest_objects(evidence.data, algorithms)} .",
    ]
    return "\n".join(lines) + "\n"


def _volume_block(
    volume: str, container_name: str, contents: Sequence[str], secondary: str | None
) -> str:
    lines = [
        f"<{volume}>",
        "    a aff4:ZipVolume ;",
        f"    aff4:stored {string_literal(container_name)} ;",
    ]
    if contents:
        lines.append("    aff4:contains " + " ,\n        ".join(f"<{c}>" for c in contents) + " ;")
    if secondary is not None:
        lines.append(f"    aff4l:imports <{secondary}> ;")
    lines[-1] = lines[-1].removesuffix(" ;") + " ."
    return "\n".join(lines) + "\n"


def hash_file_text(volume: str, data: bytes, algorithms: Sequence[HashAlgorithm]) -> str:
    """information.turtle.hashes for the given primary store bytes (draft section 10.1)."""
    statements = " ;\n".join(
        f'    aff4:hash "{compute(algorithm, data)}"^^{_DATATYPE_NAMES[algorithm]}'
        for algorithm in algorithms
    )
    return f"@prefix aff4:  <{AFF4}> .\n\n<{volume}/{PRIMARY_METADATA}>\n{statements} .\n"


def _zip_time(value: dt.datetime) -> tuple[int, int, int, int, int, int]:
    utc = value.astimezone(dt.UTC)
    return (max(utc.year, 1980), utc.month, utc.day, utc.hour, utc.minute, utc.second)


def build_container(options: BuildOptions, limits: ContainerLimits = DEFAULT_LIMITS) -> BuildResult:
    """Build a reference container. The result is re-read under the upload limits."""
    if not options.files:
        raise ValueError("a container needs at least one evidence file")
    if not options.hash_algorithms:
        raise ValueError("at least one hash algorithm is required")
    algorithms = tuple(dict.fromkeys(options.hash_algorithms))
    seed = options.seed or secrets.token_hex(16)
    created = (options.created or dt.datetime.now(dt.UTC)).replace(microsecond=0)
    volume = _arn(seed, "volume")
    file_arns = [_arn(seed, f"file/{index}") for index in range(len(options.files))]
    file_blocks = [
        _file_image_block(arn, volume, evidence, algorithms)
        for arn, evidence in zip(file_arns, options.files, strict=True)
    ]

    secondary_member: Member | None = None
    secondary_resource: str | None = None
    if options.secondary:
        secondary_text = PREFIXES + "\n" + "\n".join(file_blocks)
        secondary_bytes = secondary_text.encode("utf-8")
        secondary_resource = f"{volume}/{DEFAULT_SECONDARY}"
        secondary_member = Member(DEFAULT_SECONDARY, secondary_bytes)
        primary_parts = [
            _volume_block(volume, options.container_name, file_arns, secondary_resource)
        ]
        primary_parts.append(
            f"<{secondary_resource}>\n"
            f"    aff4:hash {_digest_objects(secondary_bytes, algorithms)} .\n"
        )
    else:
        primary_parts = [
            _volume_block(volume, options.container_name, file_arns, None),
            *file_blocks,
        ]
    primary_bytes = (PREFIXES + "\n" + "\n".join(primary_parts)).encode("utf-8")
    hashes_bytes = (
        hash_file_text(volume, primary_bytes, algorithms).encode("utf-8")
        if options.hash_file
        else None
    )

    signature_member: Member | None = None
    chain_member: Member | None = None
    chain_pem: bytes | None = None
    signature_form: SignatureForm | None = None
    generated = False
    if options.signature is not None:
        material = options.signature.material
        now = dt.datetime.now(dt.UTC)
        if material is None:
            # Valid around both the recorded build time and the actual time, so
            # a container built with a past or future `created` still verifies.
            material = generate_test_chain(
                options.signature.key_type,
                "AFF4-L Coverage Lab",
                min(created, now) - dt.timedelta(days=1),
                max(created, now) + dt.timedelta(days=3650),
            )
            generated = True
        else:
            chain = verify_chain(material.leaf, material.chain, now)
            if not chain.valid:
                raise SigningError(f"the uploaded certificate chain is not valid: {chain.detail}")
        signature_form = options.signature.form
        signature_member = Member(SIGNATURE_FILE, sign(signature_form, primary_bytes, material))
        chain_pem = material.chain_pem()
        chain_member = Member(CERTIFICATE_FILE, chain_pem)

    version = f"major={VERSION_MAJOR}\nminor={VERSION_MINOR}\ntool={TOOL_NAME}\n".encode()
    members = [
        Member(VERSION_FILE, version),
        Member(DESCRIPTION_FILE, volume.encode("utf-8")),
        Member(PRIMARY_METADATA, primary_bytes),
    ]
    if secondary_member is not None:
        members.append(secondary_member)
    if hashes_bytes is not None:
        members.append(Member(HASH_FILE, hashes_bytes))
    if signature_member is not None and chain_member is not None:
        members += [signature_member, chain_member]
    members += [
        Member(arn, evidence.data) for arn, evidence in zip(file_arns, options.files, strict=True)
    ]
    date_time = _zip_time(created)
    container = Container.of(
        Member(m.name, m.data, compress_type=STORED, date_time=date_time) for m in members
    )
    data = write_container(container)
    read_container(data, limits)
    return BuildResult(
        data=data,
        container=container,
        volume_arn=volume,
        digest=container_digest(data),
        seed=seed,
        created=created,
        hash_algorithms=algorithms,
        secondary=options.secondary,
        signature_form=signature_form,
        certificate_chain_pem=chain_pem,
        signer_generated=generated,
        hash_file=options.hash_file,
    )
