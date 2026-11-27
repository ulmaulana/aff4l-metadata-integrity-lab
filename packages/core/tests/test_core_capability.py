import pytest

from coverage_core.capability import (
    AdapterMode,
    CapabilityTable,
    CapabilityTableError,
    Protection,
    bundled_tables,
    table_for,
)
from coverage_core.results import Result, Support, Verdict, classify
from coverage_core.spec import HashAlgorithm, SignatureForm

TABLE = """
verifier = "example"
display_name = "Example"
version = "1.0"
mode = "manual"
confirmed = false
source = "docs/verifiers/example.md"

[protections]
"primary_hash.sha256" = "supported"
"primary_hash.sha512" = "not_supported"
"secondary_hash.sha256" = "unknown"
"secondary_hash.sha512" = "not_supported"
"signature.cms" = "not_supported"
"signature.raw" = "unknown"
"stream_hash" = "supported"
"""


def test_reference_table_is_bundled_and_complete() -> None:
    table = table_for("reference", "1.0.0")
    assert table.confirmed
    assert table.mode is AdapterMode.AUTOMATED
    assert all(s is Support.SUPPORTED for s in table.protections.values())
    assert ("reference", "1.0.0") in bundled_tables()


def test_every_bundled_table_lists_every_protection() -> None:
    for table in bundled_tables().values():
        assert set(table.protections) == set(Protection)


def test_support_for_combines_covering_protections() -> None:
    table = CapabilityTable.from_toml(TABLE)
    assert table.support_for([Protection.PRIMARY_HASH_SHA256, Protection.SIGNATURE_CMS]) is (
        Support.SUPPORTED
    )
    assert table.support_for([Protection.PRIMARY_HASH_SHA512, Protection.SIGNATURE_CMS]) is (
        Support.NOT_SUPPORTED
    )
    assert table.support_for([Protection.SIGNATURE_RAW, Protection.SIGNATURE_CMS]) is (
        Support.UNKNOWN
    )
    assert table.support_for([]) is Support.UNKNOWN
    assert table.to_dict()["protections"] == {
        p.value: s.value for p, s in table.protections.items()
    }


def test_malformed_tables_are_rejected() -> None:
    with pytest.raises(CapabilityTableError, match="missing protections"):
        CapabilityTable.from_toml(TABLE.replace('"stream_hash" = "supported"\n', ""))
    with pytest.raises(CapabilityTableError):
        CapabilityTable.from_toml(TABLE.replace('"supported"', '"maybe"', 1))
    with pytest.raises(CapabilityTableError):
        CapabilityTable.from_toml("not = [valid")
    with pytest.raises(CapabilityTableError):
        table_for("nobody", "0")


def test_protection_constructors() -> None:
    assert Protection.primary_hash(HashAlgorithm.SHA256) is Protection.PRIMARY_HASH_SHA256
    assert Protection.secondary_hash(HashAlgorithm.SHA512) is Protection.SECONDARY_HASH_SHA512
    assert Protection.signature(SignatureForm.RAW) is Protection.SIGNATURE_RAW


@pytest.mark.parametrize(
    ("verdict", "support", "expected"),
    [
        (Verdict.INVALID, Support.SUPPORTED, Result.DETECTED),
        (Verdict.VALID, Support.SUPPORTED, Result.MISSED),
        (Verdict.ERROR, Support.SUPPORTED, Result.ERROR),
        (Verdict.INVALID, Support.NOT_SUPPORTED, Result.NOT_SUPPORTED),
        (Verdict.ERROR, Support.NOT_SUPPORTED, Result.NOT_SUPPORTED),
        (Verdict.INVALID, Support.UNKNOWN, Result.DETECTED),
        (Verdict.VALID, Support.UNKNOWN, Result.MISSED),
    ],
)
def test_classify(verdict: Verdict, support: Support, expected: Result) -> None:
    assert classify(verdict, support) is expected


def test_result_labels() -> None:
    assert [r.label for r in Result] == ["Detected", "Missed", "Error", "Not supported"]
