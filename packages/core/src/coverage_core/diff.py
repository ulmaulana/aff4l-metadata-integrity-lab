"""Metadata diff and hash impact (PRD F9), and member comparison (PRD F5)."""

import difflib
import hashlib
from dataclasses import dataclass
from enum import StrEnum

from coverage_core.digests import BitComparison, compare_bits, compute
from coverage_core.errors import TurtleSyntaxError
from coverage_core.rdf import (
    imports,
    member_for_resource,
    parse_graph,
    primary_subject,
    recorded_digests,
    volume_arn,
)
from coverage_core.spec import HASH_FILE, PRIMARY_METADATA
from coverage_core.zipio import Container


class ChangeStatus(StrEnum):
    UNCHANGED = "unchanged"
    MODIFIED = "modified"
    ADDED = "added"
    REMOVED = "removed"


@dataclass(frozen=True, slots=True)
class MemberChange:
    name: str
    status: ChangeStatus
    source_size: int | None
    mutated_size: int | None
    source_sha256: str | None
    mutated_sha256: str | None

    def to_dict(self) -> dict[str, object]:
        return {
            "name": self.name,
            "status": self.status.value,
            "source_size": self.source_size,
            "mutated_size": self.mutated_size,
            "source_sha256": self.source_sha256,
            "mutated_sha256": self.mutated_sha256,
        }


def _sha256(data: bytes | None) -> str | None:
    return None if data is None else hashlib.sha256(data).hexdigest()


def compare_members(source: Container, mutated: Container) -> list[MemberChange]:
    """Byte-level comparison of every member, in source order then new members."""
    changes: list[MemberChange] = []
    for name in dict.fromkeys([*source.names, *mutated.names]):
        before = source.data(name)
        after = mutated.data(name)
        if before is None:
            status = ChangeStatus.ADDED
        elif after is None:
            status = ChangeStatus.REMOVED
        elif before == after:
            status = ChangeStatus.UNCHANGED
        else:
            status = ChangeStatus.MODIFIED
        changes.append(
            MemberChange(
                name,
                status,
                None if before is None else len(before),
                None if after is None else len(after),
                _sha256(before),
                _sha256(after),
            )
        )
    return changes


class LineOp(StrEnum):
    EQUAL = "equal"
    REMOVED = "removed"
    ADDED = "added"


@dataclass(frozen=True, slots=True)
class DiffLine:
    op: LineOp
    source_line: int | None
    mutated_line: int | None
    text: str

    def to_dict(self) -> dict[str, object]:
        return {
            "op": self.op.value,
            "source_line": self.source_line,
            "mutated_line": self.mutated_line,
            "text": self.text,
        }


def line_diff(source_text: str, mutated_text: str) -> list[DiffLine]:
    source_lines = source_text.splitlines()
    mutated_lines = mutated_text.splitlines()
    matcher = difflib.SequenceMatcher(a=source_lines, b=mutated_lines, autojunk=False)
    lines: list[DiffLine] = []
    for tag, a0, a1, b0, b1 in matcher.get_opcodes():
        if tag == "equal":
            lines += [
                DiffLine(LineOp.EQUAL, a0 + i + 1, b0 + i + 1, source_lines[a0 + i])
                for i in range(a1 - a0)
            ]
            continue
        lines += [DiffLine(LineOp.REMOVED, i + 1, None, source_lines[i]) for i in range(a0, a1)]
        lines += [DiffLine(LineOp.ADDED, None, i + 1, mutated_lines[i]) for i in range(b0, b1)]
    return lines


def member_diff(source: Container, mutated: Container, member: str) -> list[DiffLine]:
    """Line diff of one member; a missing member diffs as empty text."""
    before = source.data(member) or b""
    after = mutated.data(member) or b""
    return line_diff(
        before.decode("utf-8", errors="replace"), after.decode("utf-8", errors="replace")
    )


@dataclass(frozen=True, slots=True)
class HashImpact:
    """A recorded digest next to the digest recomputed from the member it covers."""

    member: str
    recorded_in: str
    algorithm: str
    recorded: str
    recomputed: str | None
    comparison: BitComparison | None

    @property
    def match(self) -> bool:
        return self.recomputed == self.recorded

    def to_dict(self) -> dict[str, object]:
        return {
            "member": self.member,
            "recorded_in": self.recorded_in,
            "algorithm": self.algorithm,
            "recorded": self.recorded,
            "recomputed": self.recomputed,
            "match": self.match,
            "differing_bits": None if self.comparison is None else self.comparison.differing,
            "differing_count": None if self.comparison is None else self.comparison.differing_count,
        }


def _impact(
    member: str, recorded_in: str, algorithm: str, recorded: str, data: bytes | None
) -> HashImpact:
    recomputed = None if data is None else compute(algorithm, data)
    comparison = None
    if recomputed is not None and len(recomputed) == len(recorded):
        try:
            comparison = compare_bits(recorded, recomputed)
        except ValueError:
            comparison = None
    return HashImpact(member, recorded_in, algorithm, recorded, recomputed, comparison)


def hash_impact(container: Container) -> list[HashImpact]:
    """Every recorded metadata digest in a container against its recomputed value."""
    impacts: list[HashImpact] = []
    primary_data = container.data(PRIMARY_METADATA)
    primary = None
    if primary_data is not None:
        try:
            primary = parse_graph(primary_data)
        except TurtleSyntaxError:
            primary = None
    volume = volume_arn(container, primary)
    hash_data = container.data(HASH_FILE)
    if hash_data is not None and volume is not None:
        try:
            hash_graph = parse_graph(hash_data)
        except TurtleSyntaxError:
            hash_graph = None
        if hash_graph is not None:
            for digest in recorded_digests(hash_graph, primary_subject(volume)):
                if digest.algorithm is not None:
                    impacts.append(
                        _impact(
                            PRIMARY_METADATA,
                            HASH_FILE,
                            digest.algorithm.value,
                            digest.value,
                            primary_data,
                        )
                    )
    if primary is not None:
        for resource in imports(primary):
            member = member_for_resource(volume, resource)
            if member is None:
                continue
            for digest in recorded_digests(primary, resource):
                if digest.algorithm is not None:
                    impacts.append(
                        _impact(
                            member,
                            PRIMARY_METADATA,
                            digest.algorithm.value,
                            digest.value,
                            container.data(member),
                        )
                    )
    return impacts
