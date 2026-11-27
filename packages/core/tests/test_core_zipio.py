import io
import zipfile

import pytest

from coverage_core.errors import ContainerRejected, RejectionReason
from coverage_core.limits import ContainerLimits
from coverage_core.zipio import DEFLATED, STORED, Container, Member, read_container, write_container


def _zip(entries: list[tuple[str, bytes, int]]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data, method in entries:
            archive.writestr(
                zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0)), data, compress_type=method
            )
    return buffer.getvalue()


def test_round_trip_keeps_members_order_and_attributes() -> None:
    container = Container.of(
        [
            Member("b.txt", b"second", compress_type=DEFLATED, date_time=(2026, 2, 3, 4, 5, 6)),
            Member("a.txt", b"first"),
        ],
        comment=b"note",
    )
    parsed = read_container(write_container(container))
    assert parsed.names == ["b.txt", "a.txt"]
    assert parsed.data("b.txt") == b"second"
    assert parsed.get("b.txt") == container.get("b.txt")
    assert parsed.comment == b"note"


def test_writing_is_deterministic() -> None:
    container = Container.of([Member("x", b"1" * 100, compress_type=DEFLATED), Member("y", b"2")])
    assert write_container(container) == write_container(container)


def test_container_helpers() -> None:
    container = Container.of([Member("a", b"1"), Member("b", b"2")])
    assert "a" in container
    assert len(container) == 2
    assert [m.name for m in container] == ["a", "b"]
    assert container.data("missing") is None
    replaced = container.replace_data("a", b"9")
    assert replaced.names == ["a", "b"]
    assert replaced.data("a") == b"9"
    assert container.remove("a").names == ["b"]


def test_duplicate_names_are_refused_in_memory() -> None:
    with pytest.raises(ValueError, match="duplicate"):
        Container.of([Member("a", b"1"), Member("a", b"2")])


def test_rejects_too_large() -> None:
    data = _zip([("a", b"x", STORED)])
    with pytest.raises(ContainerRejected) as error:
        read_container(data, ContainerLimits(max_container_bytes=len(data) - 1))
    assert error.value.reason is RejectionReason.TOO_LARGE


def test_rejects_non_zip() -> None:
    with pytest.raises(ContainerRejected) as error:
        read_container(b"not a zip archive")
    assert error.value.reason is RejectionReason.NOT_ZIP


def test_rejects_too_many_members() -> None:
    data = _zip([(f"m{i}", b"x", STORED) for i in range(3)])
    with pytest.raises(ContainerRejected) as error:
        read_container(data, ContainerLimits(max_members=2))
    assert error.value.reason is RejectionReason.TOO_MANY_MEMBERS


def test_rejects_high_compression_ratio() -> None:
    data = _zip([("zeros", b"\0" * 100_000, DEFLATED)])
    with pytest.raises(ContainerRejected) as error:
        read_container(data)
    assert error.value.reason is RejectionReason.RATIO_TOO_HIGH


def test_rejects_uncompressed_total() -> None:
    data = _zip([("a", b"x" * 600, STORED), ("b", b"y" * 600, STORED)])
    with pytest.raises(ContainerRejected) as error:
        read_container(data, ContainerLimits(max_uncompressed_bytes=1000))
    assert error.value.reason is RejectionReason.UNCOMPRESSED_TOO_LARGE


def test_rejects_unsupported_compression() -> None:
    data = _zip([("a", b"payload" * 10, zipfile.ZIP_BZIP2)])
    with pytest.raises(ContainerRejected) as error:
        read_container(data)
    assert error.value.reason is RejectionReason.UNSUPPORTED_COMPRESSION


def test_rejects_large_turtle_store() -> None:
    data = _zip([("information.turtle.2", b"#" * 2048, STORED)])
    with pytest.raises(ContainerRejected) as error:
        read_container(data, ContainerLimits(max_turtle_store_bytes=1024))
    assert error.value.reason is RejectionReason.TURTLE_TOO_LARGE


def test_signature_members_are_not_turtle_stores() -> None:
    data = _zip([("information.turtle.sig", b"#" * 2048, STORED)])
    assert read_container(data, ContainerLimits(max_turtle_store_bytes=1024)).names == [
        "information.turtle.sig"
    ]


def test_rejects_duplicate_member_names() -> None:
    buffer = io.BytesIO()
    with pytest.warns(UserWarning), zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("a", b"1")
        archive.writestr("a", b"2")
    with pytest.raises(ContainerRejected) as error:
        read_container(buffer.getvalue())
    assert error.value.reason is RejectionReason.DUPLICATE_MEMBER


def test_rejects_encrypted_member() -> None:
    data = bytearray(_zip([("a", b"secret", STORED)]))
    # Set the encryption bit in the central directory entry.
    central = data.rfind(b"PK\x01\x02")
    data[central + 8] |= 0x01
    with pytest.raises(ContainerRejected) as error:
        read_container(bytes(data))
    assert error.value.reason is RejectionReason.ENCRYPTED_MEMBER


def test_rejects_corrupt_member() -> None:
    data = bytearray(_zip([("a", b"payload-bytes", STORED)]))
    offset = data.find(b"payload-bytes")
    data[offset] ^= 0xFF
    with pytest.raises(ContainerRejected) as error:
        read_container(bytes(data))
    assert error.value.reason is RejectionReason.CORRUPT_MEMBER
