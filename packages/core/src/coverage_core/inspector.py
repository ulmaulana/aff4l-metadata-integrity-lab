"""Container inspection (PRD F3): members with their role and size, and the container digest."""

import hashlib
from dataclasses import dataclass
from enum import StrEnum

import rdflib

from coverage_core.digests import bits, container_digest
from coverage_core.errors import TurtleSyntaxError
from coverage_core.rdf import imports, member_for_resource, parse_graph, volume_arn, zip_segments
from coverage_core.spec import (
    DESCRIPTION_FILE,
    HASH_FILE,
    NAMED_CERTIFICATE,
    NAMED_SIGNATURE,
    PRIMARY_METADATA,
    VERSION_FILE,
    is_turtle_store_name,
)
from coverage_core.zipio import DEFLATED, Container


class MemberRole(StrEnum):
    VERSION = "version"
    DESCRIPTION = "description"
    PRIMARY_METADATA = "primary_metadata"
    SECONDARY_METADATA = "secondary_metadata"
    HASH_FILE = "hash_file"
    SIGNATURE = "signature"
    CERTIFICATE_CHAIN = "certificate_chain"
    EVIDENCE = "evidence"
    OTHER = "other"


@dataclass(frozen=True, slots=True)
class MemberInfo:
    name: str
    role: MemberRole
    size: int
    compressed: bool
    sha256: str
    turtle: bool

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "role": self.role.value,
            "size": self.size,
            "compressed": self.compressed,
            "sha256": self.sha256,
            "turtle": self.turtle,
        }


@dataclass(frozen=True, slots=True)
class Inspection:
    digest: str
    digest_bits: list[int]
    size: int
    volume_arn: str | None
    members: tuple[MemberInfo, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "digest": self.digest,
            "digest_bits": self.digest_bits,
            "size": self.size,
            "volume_arn": self.volume_arn,
            "members": [member.to_dict() for member in self.members],
        }


def _graph(container: Container, name: str) -> rdflib.Graph | None:
    data = container.data(name)
    if data is None:
        return None
    try:
        return parse_graph(data)
    except TurtleSyntaxError:
        return None


def inspect(data: bytes, container: Container) -> Inspection:
    """Describe a container already read with read_container."""
    primary = _graph(container, PRIMARY_METADATA)
    volume = volume_arn(container, primary)
    secondary: set[str] = set()
    merged = rdflib.Graph()
    if primary is not None:
        merged += primary
        for resource in imports(primary):
            member = member_for_resource(volume, resource)
            if member is not None:
                secondary.add(member)
                graph = _graph(container, member)
                if graph is not None:
                    merged += graph
    evidence = set(zip_segments(merged))
    members = []
    for entry in container:
        role = _role(entry.name, secondary, evidence)
        members.append(
            MemberInfo(
                name=entry.name,
                role=role,
                size=len(entry.data),
                compressed=entry.compress_type == DEFLATED,
                sha256=hashlib.sha256(entry.data).hexdigest(),
                turtle=role
                in {
                    MemberRole.PRIMARY_METADATA,
                    MemberRole.SECONDARY_METADATA,
                    MemberRole.HASH_FILE,
                }
                or (role is MemberRole.OTHER and is_turtle_store_name(entry.name)),
            )
        )
    digest = container_digest(data)
    return Inspection(digest, bits(digest), len(data), volume, tuple(members))


def _role(name: str, secondary: set[str], evidence: set[str]) -> MemberRole:
    if name == PRIMARY_METADATA:
        return MemberRole.PRIMARY_METADATA
    if name == HASH_FILE:
        return MemberRole.HASH_FILE
    if name == VERSION_FILE:
        return MemberRole.VERSION
    if name == DESCRIPTION_FILE:
        return MemberRole.DESCRIPTION
    if name in secondary:
        return MemberRole.SECONDARY_METADATA
    if NAMED_SIGNATURE.match(name) or name == "information.turtle.sig":
        return MemberRole.SIGNATURE
    if NAMED_CERTIFICATE.match(name) or name == "information.turtle.cer":
        return MemberRole.CERTIFICATE_CHAIN
    if name in evidence:
        return MemberRole.EVIDENCE
    return MemberRole.OTHER
