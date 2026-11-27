import hashlib

import pytest

from coverage_core.digests import (
    bits,
    compare_bits,
    compute,
    container_digest,
    flip_last_bit,
    is_hex_digest,
)
from coverage_core.spec import HashAlgorithm


def test_compute_matches_hashlib() -> None:
    assert compute(HashAlgorithm.SHA256, b"abc") == hashlib.sha256(b"abc").hexdigest()
    assert compute("sha512", b"abc") == hashlib.sha512(b"abc").hexdigest()
    assert compute("md5", b"abc") == hashlib.md5(b"abc", usedforsecurity=False).hexdigest()
    with pytest.raises(ValueError):
        compute("crc32", b"abc")


def test_container_digest_is_sha256() -> None:
    assert container_digest(b"x") == hashlib.sha256(b"x").hexdigest()


def test_bits_are_msb_first() -> None:
    assert bits("80") == [1, 0, 0, 0, 0, 0, 0, 0]
    assert len(bits(compute(HashAlgorithm.SHA256, b""))) == 256


def test_compare_bits_counts_differences() -> None:
    comparison = compare_bits("00ff", "01fe")
    assert comparison.differing == [7, 15]
    assert comparison.differing_count == 2
    with pytest.raises(ValueError):
        compare_bits("00", "0000")


def test_flip_last_bit_changes_one_bit() -> None:
    digest = compute(HashAlgorithm.SHA256, b"abc")
    flipped = flip_last_bit(digest)
    assert compare_bits(digest, flipped).differing_count == 1


def test_is_hex_digest() -> None:
    digest = compute(HashAlgorithm.SHA512, b"abc")
    assert is_hex_digest(digest, HashAlgorithm.SHA512)
    assert not is_hex_digest(digest, HashAlgorithm.SHA256)
    assert not is_hex_digest(digest.upper(), HashAlgorithm.SHA512)
