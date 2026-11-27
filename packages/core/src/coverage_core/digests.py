"""Digest computation and bit-level comparison used by the digest grids."""

import hashlib
from dataclasses import dataclass

from coverage_core.spec import HashAlgorithm

_HEX = frozenset("0123456789abcdef")


def compute(algorithm: HashAlgorithm | str, data: bytes) -> str:
    """Lowercase hex digest of data."""
    name = algorithm.value if isinstance(algorithm, HashAlgorithm) else algorithm
    if name not in {"md5", "sha1", "sha256", "sha512"}:
        raise ValueError(f"unsupported digest algorithm {name!r}")
    return hashlib.new(name, data, usedforsecurity=name in {"sha256", "sha512"}).hexdigest()


def container_digest(data: bytes) -> str:
    """The container digest: SHA-256 of the container bytes."""
    return hashlib.sha256(data).hexdigest()


def is_hex_digest(value: str, algorithm: HashAlgorithm) -> bool:
    return len(value) == algorithm.hex_length and set(value) <= _HEX


def bits(hex_digest: str) -> list[int]:
    """The digest as bits, most significant bit of the first byte first."""
    raw = bytes.fromhex(hex_digest)
    return [(byte >> (7 - offset)) & 1 for byte in raw for offset in range(8)]


@dataclass(frozen=True, slots=True)
class BitComparison:
    """Two digests compared bit by bit (PRD F9, DESIGN digest grid)."""

    first: list[int]
    second: list[int]
    differing: list[int]

    @property
    def differing_count(self) -> int:
        return len(self.differing)


def compare_bits(first_hex: str, second_hex: str) -> BitComparison:
    first = bits(first_hex)
    second = bits(second_hex)
    if len(first) != len(second):
        raise ValueError("digests differ in length")
    differing = [index for index, (a, b) in enumerate(zip(first, second, strict=True)) if a != b]
    return BitComparison(first=first, second=second, differing=differing)


def flip_last_bit(hex_digest: str) -> str:
    """A digest that differs from the input in exactly its lowest bit."""
    last = int(hex_digest[-1], 16) ^ 0x1
    return hex_digest[:-1] + format(last, "x")
