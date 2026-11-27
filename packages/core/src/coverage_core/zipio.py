"""Reading and writing evidence containers in memory.

Containers are never extracted to disk. Member names are kept as data and are
never used as file system paths.

Writing is deterministic: the same members in the same order with the same
attributes always produce the same bytes (PRD F10).
"""

import io
import struct
import zipfile
import zlib
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field, replace
from typing import Self

from coverage_core.errors import ContainerRejected, RejectionReason
from coverage_core.limits import DEFAULT_LIMITS, ContainerLimits
from coverage_core.spec import is_turtle_store_name

STORED = zipfile.ZIP_STORED
DEFLATED = zipfile.ZIP_DEFLATED
FIXED_DATE_TIME = (1980, 1, 1, 0, 0, 0)
UNIX_FILE_ATTRIBUTES = 0o100644 << 16
DEFLATE_LEVEL = 6

# Local file header: signature, version, flags, method, time, date, CRC,
# compressed size, uncompressed size, name length, extra length.
_LOCAL_HEADER = struct.Struct("<4s5H3I2H")
_LOCAL_SIGNATURE = b"PK\x03\x04"


def _unpack_local_header(header: bytes) -> tuple[bytes, int, int]:
    fields = _LOCAL_HEADER.unpack(header)
    return fields[0], fields[9], fields[10]


@dataclass(frozen=True, slots=True)
class Member:
    """One file inside a container, with the ZIP attributes needed to write it again."""

    name: str
    data: bytes
    compress_type: int = STORED
    date_time: tuple[int, int, int, int, int, int] = FIXED_DATE_TIME
    external_attr: int = UNIX_FILE_ATTRIBUTES
    create_system: int = 3
    comment: bytes = b""

    def with_data(self, data: bytes) -> "Member":
        return replace(self, data=data)


@dataclass(frozen=True, slots=True)
class Container:
    """An evidence container held in memory: an ordered list of members."""

    members: tuple[Member, ...]
    comment: bytes = b""
    _index: dict[str, int] = field(default_factory=dict, compare=False, repr=False)

    def __post_init__(self) -> None:
        index: dict[str, int] = {}
        for position, member in enumerate(self.members):
            if member.name in index:
                raise ValueError(f"duplicate member name {member.name!r}")
            index[member.name] = position
        object.__setattr__(self, "_index", index)

    @classmethod
    def of(cls, members: Iterable[Member], comment: bytes = b"") -> Self:
        return cls(tuple(members), comment)

    def __contains__(self, name: object) -> bool:
        return name in self._index

    def __iter__(self) -> Iterator[Member]:
        return iter(self.members)

    def __len__(self) -> int:
        return len(self.members)

    @property
    def names(self) -> list[str]:
        return [member.name for member in self.members]

    def get(self, name: str) -> Member | None:
        position = self._index.get(name)
        return None if position is None else self.members[position]

    def data(self, name: str) -> bytes | None:
        member = self.get(name)
        return None if member is None else member.data

    def replace_data(self, name: str, data: bytes) -> "Container":
        """Return a copy with one member's content replaced, keeping its position and attributes."""
        position = self._index[name]
        members = list(self.members)
        members[position] = members[position].with_data(data)
        return Container(tuple(members), self.comment)

    def remove(self, name: str) -> "Container":
        position = self._index[name]
        members = self.members[:position] + self.members[position + 1 :]
        return Container(members, self.comment)


def read_container(data: bytes, limits: ContainerLimits = DEFAULT_LIMITS) -> Container:
    """Parse container bytes in memory, enforcing every limit before decompressing."""
    if len(data) > limits.max_container_bytes:
        raise ContainerRejected(
            RejectionReason.TOO_LARGE,
            f"container is {len(data)} bytes; the limit is {limits.max_container_bytes}",
        )
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, OSError, ValueError) as error:
        raise ContainerRejected(RejectionReason.NOT_ZIP, str(error)) from error

    with archive:
        infos = archive.infolist()
        _check_directory(infos, limits)
        bounds = _data_bounds(infos, getattr(archive, "start_dir", len(data)))
        members = [_read_member(data, info, bounds[id(info)]) for info in infos]
        return Container(tuple(members), archive.comment)


def _check_directory(infos: list[zipfile.ZipInfo], limits: ContainerLimits) -> None:
    if len(infos) > limits.max_members:
        raise ContainerRejected(
            RejectionReason.TOO_MANY_MEMBERS,
            f"container has {len(infos)} members; the limit is {limits.max_members}",
        )
    seen: set[str] = set()
    total_uncompressed = 0
    total_compressed = 0
    for info in infos:
        if info.filename in seen:
            raise ContainerRejected(
                RejectionReason.DUPLICATE_MEMBER, f"member {info.filename!r} appears twice"
            )
        seen.add(info.filename)
        if info.flag_bits & 0x1:
            raise ContainerRejected(
                RejectionReason.ENCRYPTED_MEMBER, f"member {info.filename!r} is encrypted"
            )
        if info.compress_type not in limits.allowed_compression_methods:
            raise ContainerRejected(
                RejectionReason.UNSUPPORTED_COMPRESSION,
                f"member {info.filename!r} uses compression method {info.compress_type}",
            )
        if info.compress_size > 0 and (
            info.file_size / info.compress_size > limits.max_compression_ratio
        ):
            raise ContainerRejected(
                RejectionReason.RATIO_TOO_HIGH,
                f"member {info.filename!r} has a compression ratio above "
                f"{limits.max_compression_ratio:g}",
            )
        if is_turtle_store_name(info.filename) and info.file_size > limits.max_turtle_store_bytes:
            raise ContainerRejected(
                RejectionReason.TURTLE_TOO_LARGE,
                f"Turtle store {info.filename!r} is {info.file_size} bytes; the limit is "
                f"{limits.max_turtle_store_bytes}",
            )
        total_uncompressed += info.file_size
        total_compressed += info.compress_size
    if total_uncompressed > limits.max_uncompressed_bytes:
        raise ContainerRejected(
            RejectionReason.UNCOMPRESSED_TOO_LARGE,
            f"members expand to {total_uncompressed} bytes; the limit is "
            f"{limits.max_uncompressed_bytes}",
        )
    if total_compressed > 0 and total_uncompressed / total_compressed > (
        limits.max_compression_ratio
    ):
        raise ContainerRejected(
            RejectionReason.RATIO_TOO_HIGH,
            f"container has a compression ratio above {limits.max_compression_ratio:g}",
        )


def _data_bounds(infos: list[zipfile.ZipInfo], directory_start: int) -> dict[int, int]:
    """For each member, the offset its data must end before: the next local header."""
    ordered = sorted(infos, key=lambda info: info.header_offset)
    bounds: dict[int, int] = {}
    for position, info in enumerate(ordered):
        following = ordered[position + 1].header_offset if position + 1 < len(ordered) else None
        bounds[id(info)] = following if following is not None else directory_start
    return bounds


def _read_member(data: bytes, info: zipfile.ZipInfo, limit: int) -> Member:
    """Read one member from the raw archive bytes.

    The member is decompressed from its own data slice with a bound of its
    declared size, so neither a lying size header nor overlapping members can
    make it expand further, and a Deflate stream must end exactly there.
    """
    name = info.filename

    def corrupt(detail: str) -> ContainerRejected:
        return ContainerRejected(RejectionReason.CORRUPT_MEMBER, f"member {name!r}: {detail}")

    offset = info.header_offset
    header = data[offset : offset + _LOCAL_HEADER.size]
    if len(header) != _LOCAL_HEADER.size:
        raise corrupt("the local header is truncated")
    signature, name_length, extra_length = _unpack_local_header(header)
    if signature != _LOCAL_SIGNATURE:
        raise corrupt("the local header signature is missing")
    encoding = "utf-8" if info.flag_bits & 0x800 else "cp437"
    local_name = data[offset + _LOCAL_HEADER.size : offset + _LOCAL_HEADER.size + name_length]
    try:
        expected_name = info.orig_filename.encode(encoding)
    except UnicodeEncodeError:
        expected_name = local_name
    if local_name != expected_name:
        raise corrupt("the local and central directory names differ")
    start = offset + _LOCAL_HEADER.size + name_length + extra_length
    end = start + info.compress_size
    if end > limit:
        raise corrupt("its data overlaps the next member or the central directory")
    raw = data[start:end]
    if info.compress_type == STORED:
        content = raw
    else:
        decompressor = zlib.decompressobj(-zlib.MAX_WBITS)
        try:
            content = decompressor.decompress(raw, info.file_size + 1)
        except zlib.error as error:
            raise corrupt(f"the Deflate stream is invalid: {error}") from error
        if not decompressor.eof:
            raise corrupt("the Deflate stream does not end where its declared size says")
    if len(content) != info.file_size:
        raise corrupt(f"it holds {len(content)} bytes but declares {info.file_size}")
    if zlib.crc32(content) != info.CRC:
        raise corrupt("its CRC-32 does not match")
    return Member(
        name=info.filename,
        data=content,
        compress_type=info.compress_type,
        date_time=info.date_time,
        external_attr=info.external_attr,
        create_system=info.create_system,
        comment=info.comment,
    )


def write_container(container: Container) -> bytes:
    """Serialize a container. Extra fields are not written; everything else is preserved."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, mode="w", allowZip64=False) as archive:
        archive.comment = container.comment
        for member in container.members:
            info = zipfile.ZipInfo(member.name, date_time=member.date_time)
            info.compress_type = member.compress_type
            info.external_attr = member.external_attr
            info.create_system = member.create_system
            info.comment = member.comment
            archive.writestr(
                info,
                member.data,
                compress_type=member.compress_type,
                compresslevel=DEFLATE_LEVEL if member.compress_type == DEFLATED else None,
            )
    return buffer.getvalue()
