"""Adapters for the third-party verifiers: factum-rs, aff4-forensic and Gemino.

No third-party binary runs here. The aff4-forensic adapter is exercised with a
SYNTHETIC test double of the harness: a small Python script written into
tmp_path that prints contract-shaped JSON. Its output is a parser input made up
for these tests; it is not aff4-forensic output and says nothing about how
aff4-forensic behaves on any container.
"""

import datetime as dt
import json
import shutil
import sys
from pathlib import Path

import pytest

from coverage_core.adapters import (
    Aff4ForensicAdapter,
    FactumAdapter,
    GeminoAdapter,
    ManualAdapter,
    ReferenceAdapter,
    registry,
)
from coverage_core.adapters import aff4_forensic as harness
from coverage_core.capability import AdapterMode
from coverage_core.mutations import MutationId, MutationRequest, mutate
from coverage_core.process import WORKDIR_PLACEHOLDER, CommandRecord
from coverage_core.profile import Profile
from coverage_core.results import Result, Support, Verdict
from coverage_core.runs import execute_run, record_manual_run
from coverage_core.spec import HashAlgorithm, SignatureForm

PROFILE = Profile(HashAlgorithm.SHA256, SignatureForm.RAW)
REPOSITORY = Path(__file__).resolve().parents[3]

# --- synthetic harness output (contract-shaped, made up for the parser) ---------

SYNTHETIC_NOTE = "synthetic test double, not aff4-forensic output"


def _object(
    verdict: str,
    checks: list[dict[str, str]],
    error: str | None = None,
    **overrides: object,
) -> dict[str, object]:
    data: dict[str, object] = {
        "harness_version": "0.1.0",
        "library": "aff4-forensic",
        "library_version": "0.1.2",
        "verdict": verdict,
        "checks": checks,
        "error": error,
    }
    data.update(overrides)
    return data


def _audit(outcome: str = "completed", detail: str = SYNTHETIC_NOTE) -> dict[str, str]:
    return {"name": "audit_image", "outcome": outcome, "detail": detail}


def _finding() -> dict[str, str]:
    return {"name": "AFF4-HASH-MISMATCH", "outcome": "finding", "detail": SYNTHETIC_NOTE}


VALID = _object("valid", [_audit()])
INVALID = _object("invalid", [_audit(), _finding()])
LIBRARY_ERROR = _object("error", [_audit("error")], error=SYNTHETIC_NOTE)
USAGE_ERROR = _object("error", [], error=SYNTHETIC_NOTE)


def _record(
    output: str,
    exit_code: int | None = 0,
    *,
    timed_out: bool = False,
    truncated: bool = False,
) -> CommandRecord:
    return CommandRecord(
        argv=("aff4-forensic-harness", f"{WORKDIR_PLACEHOLDER}/container.aff4"),
        exit_code=exit_code,
        output=output,
        output_truncated=truncated,
        duration_ms=1,
        timed_out=timed_out,
        sandboxed=False,
    )


def _line(data: object) -> str:
    return json.dumps(data) + "\n"


# --- registry, capability tables, health ------------------------------------------


def test_registry_order_and_modes() -> None:
    adapters = registry()
    assert list(adapters) == [
        "reference",
        "factum-rs",
        "aff4-forensic",
        "gemino",
        "factum-rs-library",
        "gemino-library",
    ]
    assert isinstance(adapters["reference"], ReferenceAdapter)
    assert isinstance(adapters["factum-rs"], FactumAdapter)
    assert isinstance(adapters["aff4-forensic"], Aff4ForensicAdapter)
    assert isinstance(adapters["gemino"], GeminoAdapter)
    assert adapters["factum-rs"].mode is AdapterMode.MANUAL
    assert adapters["gemino"].mode is AdapterMode.MANUAL
    assert adapters["aff4-forensic"].mode is AdapterMode.AUTOMATED


@pytest.mark.parametrize(
    ("adapter", "version", "display_name", "confirmed"),
    [
        (FactumAdapter(), "2.6.0", "factum-rs", False),
        (Aff4ForensicAdapter(), "0.1.2", "aff4-forensic", True),
        (GeminoAdapter(), "2.11.0", "Gemino", False),
    ],
)
def test_capability_tables_resolve(
    adapter: FactumAdapter | Aff4ForensicAdapter | GeminoAdapter,
    version: str,
    display_name: str,
    confirmed: bool,
) -> None:
    table = adapter.capabilities
    assert (table.verifier, table.version) == (adapter.key, version)
    assert adapter.version == version
    assert adapter.display_name == display_name == table.display_name
    assert table.mode is adapter.mode
    assert table.confirmed is confirmed
    assert (REPOSITORY / table.source).is_file()


def test_manual_adapters_are_always_healthy() -> None:
    for adapter in (FactumAdapter(), GeminoAdapter()):
        assert isinstance(adapter, ManualAdapter)
        assert adapter.health().ok


def test_health_without_a_harness(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(harness.HARNESS_ENV, raising=False)
    monkeypatch.setattr(shutil, "which", lambda name: None)
    health = Aff4ForensicAdapter().health()
    assert not health.ok
    assert harness.HARNESS_ENV in health.detail


def test_health_with_a_configured_harness(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv(harness.HARNESS_ENV, sys.executable)
    assert Aff4ForensicAdapter().health().ok
    monkeypatch.setenv(harness.HARNESS_ENV, str(tmp_path / "missing"))
    assert not Aff4ForensicAdapter().health().ok
    monkeypatch.setenv(harness.HARNESS_ENV, str(tmp_path))
    assert "not a file" in Aff4ForensicAdapter().health().detail


def test_health_finds_the_harness_on_path(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(harness.HARNESS_ENV, raising=False)
    seen: list[str] = []

    def which(name: str) -> str:
        seen.append(name)
        return sys.executable

    monkeypatch.setattr(shutil, "which", which)
    assert Aff4ForensicAdapter().health().ok
    assert seen == ["aff4-forensic-harness"]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX permission bits")
def test_health_rejects_a_non_executable_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    binary = tmp_path / "aff4-forensic-harness"
    binary.write_text("not a program\n", encoding="utf-8")
    binary.chmod(0o644)
    monkeypatch.setenv(harness.HARNESS_ENV, str(binary))
    assert "not executable" in Aff4ForensicAdapter().health().detail


# --- contract parsing, every branch -----------------------------------------------


def test_exit_zero_valid() -> None:
    result = harness.interpret(_record(_line(VALID)))
    assert result.verdict is Verdict.VALID
    assert result.error is None
    assert result.report is not None
    assert result.report.checks == (_audit(),)


def test_exit_zero_invalid_keeps_findings_verbatim() -> None:
    result = harness.interpret(_record(_line(INVALID)))
    assert result.verdict is Verdict.INVALID
    assert result.report is not None
    assert result.report.checks == (_audit(), _finding())


def test_windows_line_ending_is_accepted() -> None:
    assert harness.interpret(_record(json.dumps(VALID) + "\r\n")).verdict is Verdict.VALID


def test_exit_three_is_an_error_with_the_library_message() -> None:
    result = harness.interpret(_record(_line(LIBRARY_ERROR), 3))
    assert result.verdict is Verdict.ERROR
    assert result.error == f"exit code 3 (the library returned an error): {SYNTHETIC_NOTE}"
    assert result.report is not None


def test_exit_two_with_a_usage_line_is_an_error() -> None:
    output = "usage: aff4-forensic-harness <container-path>\n" + _line(USAGE_ERROR)
    result = harness.interpret(_record(output, 2))
    assert result.verdict is Verdict.ERROR
    assert result.error == f"exit code 2 (usage or I/O error): {SYNTHETIC_NOTE}"


def test_error_exit_without_an_object() -> None:
    result = harness.interpret(_record("thread 'main' panicked\n", 3))
    assert result.verdict is Verdict.ERROR
    assert result.report is None
    assert result.error == "exit code 3 (the library returned an error), no contract object"


def test_timeout_and_truncation_are_errors() -> None:
    timed_out = harness.interpret(_record("", None, timed_out=True))
    assert (timed_out.verdict, timed_out.error) == (Verdict.ERROR, "the harness timed out")
    truncated = harness.interpret(_record(_line(VALID), truncated=True))
    assert truncated.verdict is Verdict.ERROR
    assert truncated.error == "the harness output exceeded 64 KiB"


@pytest.mark.parametrize("code", [1, 101, -9])
def test_unexpected_exit_codes_are_errors(code: int) -> None:
    result = harness.interpret(_record(_line(VALID), code))
    assert result.verdict is Verdict.ERROR
    assert result.error == f"unexpected exit code {code}"


@pytest.mark.parametrize(
    ("output", "reason"),
    [
        ("", "no output"),
        ("\n", "no output"),
        (_line(VALID) + _line(VALID), "more than one line"),
        ("note\n" + _line(VALID), "more than one line"),
        ("{not json\n", "not JSON"),
        ("[1, 2]\n", "not an object"),
        (_line({k: v for k, v in VALID.items() if k != "error"}), "keys"),
        (_line({**VALID, "extra": 1}), "keys"),
        (_line({**VALID, "verdict": "maybe"}), "unknown verdict"),
        (_line({**VALID, "verdict": 1}), "verdict is not a string"),
        (_line({**VALID, "checks": {}}), "checks is not an array"),
        (_line({**VALID, "checks": ["x"]}), "a check is not an object"),
        (_line({**VALID, "checks": [{"name": "audit_image"}]}), "a check has the keys"),
        (
            _line({**VALID, "checks": [{"name": 1, "outcome": "completed", "detail": ""}]}),
            "name is not a string",
        ),
        (_line({**VALID, "error": 5}), "neither null nor a string"),
        (_line({**VALID, "harness_version": None}), "harness_version is not a string"),
        (_line({**VALID, "library": "aff4"}), "not aff4-forensic 0.1.2"),
        (_line({**VALID, "library_version": "0.2.0"}), "not aff4-forensic 0.1.2"),
        (_line({**VALID, "verdict": "error"}), "verdict error"),
        (_line({**VALID, "error": "x"}), "verdict error"),
        (_line({**VALID, "checks": []}), "no checks"),
        (_line({**VALID, "checks": [_audit("error")]}), "not a completed audit_image"),
        (_line({**VALID, "checks": [_finding()]}), "not a completed audit_image"),
        (_line({**VALID, "checks": [_audit(), _audit()]}), "not a finding"),
        (_line({**VALID, "checks": [_audit(), _finding()]}), "verdict valid with 1 finding"),
        (_line({**INVALID, "checks": [_audit()]}), "verdict invalid with 0 finding"),
    ],
)
def test_exit_zero_contract_violations_are_errors(output: str, reason: str) -> None:
    result = harness.interpret(_record(output))
    assert result.verdict is Verdict.ERROR
    assert result.report is None
    assert result.error is not None
    assert result.error.startswith("exit code 0, output breaks the contract: ")
    assert reason in result.error


# --- runs through the synthetic double --------------------------------------------

DOUBLE = """\
# SYNTHETIC TEST DOUBLE for coverage_core's aff4-forensic adapter tests.
# It prints made-up, contract-shaped JSON. It is NOT aff4-forensic, does not
# call aff4-forensic, and its output is not aff4-forensic output.
import json
import os
import sys
import time

mode, path = sys.argv[1], sys.argv[2]
if os.path.basename(path) != "container.aff4" or not os.path.isfile(path):
    sys.exit(9)
with open(path, "rb") as handle:
    size = len(handle.read())
note = "synthetic test double, not aff4-forensic output; %d bytes" % size


def emit(verdict, checks, error=None):
    sys.stdout.write(json.dumps({
        "harness_version": "0.1.0",
        "library": "aff4-forensic",
        "library_version": "0.1.2",
        "verdict": verdict,
        "checks": checks,
        "error": error,
    }) + "\\n")
    sys.stdout.flush()


audit = {"name": "audit_image", "outcome": "completed", "detail": note}
if mode == "valid":
    emit("valid", [audit])
elif mode == "invalid":
    emit("invalid", [audit, {"name": "AFF4-HASH-MISMATCH", "outcome": "finding", "detail": note}])
elif mode == "library-error":
    emit("error", [{"name": "audit_image", "outcome": "error", "detail": note}], note)
    sys.exit(3)
elif mode == "sleep":
    time.sleep(30)
"""


@pytest.fixture
def double(tmp_path: Path) -> Path:
    script = tmp_path / "synthetic_harness_double.py"
    script.write_text(DOUBLE, encoding="utf-8")
    return script


def _adapter(script: Path, mode: str, timeout: float = 30.0) -> Aff4ForensicAdapter:
    return Aff4ForensicAdapter((sys.executable, "-I", str(script), mode), timeout=timeout)


def test_run_writes_the_container_under_a_fixed_name(
    double: Path, tmp_path: Path, raw_source: bytes
) -> None:
    workdir = tmp_path / "work"
    workdir.mkdir()
    outcome = _adapter(double, "valid").run(raw_source, PROFILE, workdir=workdir)
    assert (workdir / "container.aff4").read_bytes() == raw_source
    assert outcome.verdict is Verdict.VALID
    assert outcome.exit_code == 0
    assert outcome.error is None
    assert outcome.checks[0]["detail"].endswith(f"; {len(raw_source)} bytes")
    (command,) = outcome.commands
    assert command.argv[-1] == str(Path(WORKDIR_PLACEHOLDER) / "container.aff4")
    assert outcome.details == {
        "harness_version": "0.1.0",
        "library": "aff4-forensic",
        "library_version": "0.1.2",
    }


def test_run_reports_errors_of_the_double(double: Path, tmp_path: Path) -> None:
    failed = _adapter(double, "library-error").run(b"x", PROFILE, workdir=tmp_path)
    assert failed.verdict is Verdict.ERROR
    assert failed.exit_code == 3
    assert failed.error is not None
    assert failed.error.startswith("exit code 3 (the library returned an error): ")
    unknown = _adapter(double, "no-such-mode").run(b"x", PROFILE, workdir=tmp_path)
    assert unknown.verdict is Verdict.ERROR
    assert unknown.error == "exit code 0, output breaks the contract: no output"


def test_run_times_out(double: Path, tmp_path: Path) -> None:
    outcome = _adapter(double, "sleep", timeout=1.0).run(b"x", PROFILE, workdir=tmp_path)
    assert outcome.verdict is Verdict.ERROR
    assert outcome.error == "the harness timed out"
    assert outcome.exit_code is None
    assert outcome.commands[0].timed_out


def test_run_without_a_harness_is_an_error(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv(harness.HARNESS_ENV, raising=False)
    monkeypatch.setattr(shutil, "which", lambda name: None)
    outcome = Aff4ForensicAdapter().run(b"x", PROFILE, workdir=tmp_path)
    assert outcome.verdict is Verdict.ERROR
    assert outcome.error is not None
    assert harness.HARNESS_ENV in outcome.error
    assert not (tmp_path / "container.aff4").exists()


def test_execute_run_with_the_aff4_forensic_adapter(double: Path, raw_source: bytes) -> None:
    baseline = mutate(MutationRequest(MutationId.M12, PROFILE), raw_source)
    manifest = execute_run(_adapter(double, "valid"), baseline.recipe, baseline.data, PROFILE)
    assert manifest.verifier == "aff4-forensic"
    assert manifest.verifier_version == "0.1.2"
    assert manifest.mode is AdapterMode.AUTOMATED
    assert manifest.capability_confirmed
    assert manifest.baseline_verdict is Verdict.VALID
    assert manifest.exit_code == 0
    edited = mutate(MutationRequest(MutationId.M11, PROFILE), raw_source)
    manifest = execute_run(_adapter(double, "invalid"), edited.recipe, edited.data, PROFILE)
    assert manifest.verdict is Verdict.INVALID
    assert manifest.support is Support.NOT_SUPPORTED
    assert manifest.result is Result.NOT_SUPPORTED
    assert manifest.checks[1]["name"] == "AFF4-HASH-MISMATCH"


@pytest.mark.parametrize(
    ("adapter", "m1_result", "m11_result"),
    [
        (FactumAdapter(), Result.DETECTED, Result.DETECTED),
        (GeminoAdapter(), Result.NOT_SUPPORTED, Result.DETECTED),
    ],
)
def test_manual_adapters_end_to_end(
    adapter: FactumAdapter | GeminoAdapter,
    m1_result: Result,
    m11_result: Result,
    raw_source: bytes,
) -> None:
    edited = mutate(MutationRequest(MutationId.M1, PROFILE), raw_source)
    with pytest.raises(ValueError, match="manual verifier"):
        execute_run(adapter, edited.recipe, edited.data, PROFILE)
    for mutation, expected in ((MutationId.M1, m1_result), (MutationId.M11, m11_result)):
        result = mutate(MutationRequest(mutation, PROFILE), raw_source)
        manifest = record_manual_run(
            adapter,
            result.recipe,
            result.digest,
            PROFILE,
            verdict=Verdict.INVALID,
            tool_version=f"{adapter.version} (About dialog, recorded in this test)",
            note="test input for the manual-run path",
            evidence_sha256=None,
            started_at=dt.datetime.now(dt.UTC),
        )
        assert manifest.manual
        assert manifest.verifier == adapter.key
        assert manifest.verifier_version == adapter.version
        assert not manifest.capability_confirmed
        assert manifest.result is expected
