"""Reading a recorded table and mapping what a tool showed to a verdict.

Every shown text and verdict below is a FIXTURE written for the test, not an
observation of factum-rs or Gemino.
"""

import pytest

from coverage_core.adapters import registry
from coverage_core.manual_import import (
    COLUMNS,
    ManualImportError,
    Observation,
    read_observations,
    resolve_verifier,
    shown_verdict,
)
from coverage_core.results import Verdict

SHA = "a" * 64
HEADER = ",".join(COLUMNS)


def _obs(verifier: str, shown: str, message: str = "") -> Observation:
    return Observation(verifier, "f.aff4l", SHA, shown, message, "f.png", 2)


@pytest.mark.parametrize(
    ("verifier", "shown", "expected"),
    [
        ("factum-rs", "\u2713 3 files verified", Verdict.VALID),
        ("factum-rs", "\u26a0 2 warnings", Verdict.VALID),
        ("factum-rs", "\u2717 2 failures", Verdict.INVALID),
        ("factum-rs", "\u2717 2 failures, 1 warnings", Verdict.INVALID),
        ("factum-rs", "Verification failed: boom", Verdict.ERROR),
        ("gemino", "Done", Verdict.VALID),
        ("gemino", "Hash Verification Error", Verdict.INVALID),
        ("gemino", "Unable to Verify", Verdict.ERROR),
        ("gemino", "valid", Verdict.VALID),
    ],
)
def test_shown_text_maps_by_the_documented_rule(
    verifier: str, shown: str, expected: Verdict
) -> None:
    assert shown_verdict(_obs(verifier, shown)) is expected


def test_the_examiners_explicit_verdict_decides_an_unknown_text() -> None:
    assert shown_verdict(_obs("gemino", "stuck", "hung at Preparing => Error")) is Verdict.ERROR
    with pytest.raises(ManualImportError, match="cannot read 'stuck'"):
        shown_verdict(_obs("gemino", "stuck"))
    with pytest.raises(ManualImportError, match="fix the row"):
        shown_verdict(_obs("gemino", "Done", "=> Invalid"))


@pytest.mark.parametrize(
    ("verifier", "shown"),
    [
        ("factum-rs", "⚠ 1 warnings ✗ 2 failures"),
        ("factum-rs", "✓ 3 files verified, Verification failed"),
        ("gemino", "Done, Hash Verification Error"),
    ],
)
def test_text_with_markers_of_two_verdicts_is_refused_unless_the_examiner_decides(
    verifier: str, shown: str
) -> None:
    with pytest.raises(ManualImportError, match="more than one verdict"):
        shown_verdict(_obs(verifier, shown))
    assert shown_verdict(_obs(verifier, shown, "=> Invalid")) is Verdict.INVALID


def test_verifier_names_resolve_to_manual_adapters_only() -> None:
    adapters = registry()
    assert resolve_verifier("factum", adapters) == "factum-rs"
    assert resolve_verifier("gemino", adapters) == "gemino"
    for name in ("reference", "aff4-forensic", "nothing"):
        with pytest.raises(ManualImportError):
            resolve_verifier(name, adapters)


def test_read_observations_checks_columns_digest_and_required_cells() -> None:
    adapters = registry()
    good = f"{HEADER}\nfactum,f.aff4l,{SHA.upper()},✓ ok,,f.png\n"
    [row] = read_observations(good, adapters)
    assert (row.verifier, row.sha256, row.row) == ("factum-rs", SHA, 2)
    with pytest.raises(ManualImportError, match="columns"):
        read_observations("verifier,file\nfactum,f\n", adapters)
    with pytest.raises(ManualImportError, match="64 hex"):
        read_observations(f"{HEADER}\nfactum,f,abc,✓,,f.png\n", adapters)
    with pytest.raises(ManualImportError, match="verdict_shown is empty"):
        read_observations(f"{HEADER}\nfactum,f,{SHA},,,f.png\n", adapters)
    with pytest.raises(ManualImportError, match="screenshot is empty"):
        read_observations(f"{HEADER}\nfactum,f,{SHA},✓,,\n", adapters)
