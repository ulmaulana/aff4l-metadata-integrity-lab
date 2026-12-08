"""Adapters of the library-path measurements (ADR 0010): factum-rs and Gemino.

No third-party code runs here. The adapters are exercised with SYNTHETIC test
doubles of the harnesses: small Python scripts written into tmp_path that print
contract-shaped JSON. Their output is a parser input made up for these tests;
it is not factum or Gemino output and says nothing about how either behaves on
any container.
"""

import json
import sys
from pathlib import Path

import pytest

from coverage_core.adapters import (
    FactumAdapter,
    FactumLibraryAdapter,
    GeminoAdapter,
    GeminoLibraryAdapter,
    registry,
)
from coverage_core.adapters.library_harness import FACTUM, GEMINO, HarnessSpec, interpret
from coverage_core.capability import AdapterMode, table_for
from coverage_core.process import CommandRecord
from coverage_core.profile import Profile
from coverage_core.results import Support, Verdict
from coverage_core.spec import HashAlgorithm, SignatureForm

PROFILE = Profile(HashAlgorithm.SHA256, SignatureForm.RAW)
SYNTHETIC_NOTE = "synthetic test double, not harness output"


def _object(
    spec: HarnessSpec, verdict: str, checks: list[dict[str, str]], **extra: object
) -> dict[str, object]:
    data: dict[str, object] = {
        "harness_version": "0.1.0",
        "library": spec.library,
        "library_version": spec.library_version,
        "verdict": verdict,
        "checks": checks,
        "error": None,
    }
    data.update(extra)
    return data


def _check(name: str, outcome: str, detail: str = SYNTHETIC_NOTE) -> dict[str, str]:
    return {"name": name, "outcome": outcome, "detail": detail}


def _factum(verdict: str, *outcomes: str) -> dict[str, object]:
    checks = [_check("verify_container_file", "completed")]
    checks += [_check(f"code_{i}", outcome) for i, outcome in enumerate(outcomes)]
    return _object(FACTUM, verdict, checks)


def _gemino(verdict: str, status: str) -> dict[str, object]:
    checks = [_check("environment", "recorded"), _check("VerifyThread", status)]
    return _object(GEMINO, verdict, checks)


def _record(data: object, code: int = 0) -> CommandRecord:
    output = data if isinstance(data, str) else json.dumps(data)
    return CommandRecord(
        argv=("harness",),
        exit_code=code,
        output=output + "\n",
        output_truncated=False,
        duration_ms=1,
        timed_out=False,
        sandboxed=False,
    )


def _script(tmp_path: Path, payload: object, code: int = 0) -> list[str]:
    script = tmp_path / "double.py"
    text = payload if isinstance(payload, str) else json.dumps(payload)
    script.write_text(f"import sys\nprint({text!r})\nsys.exit({code})\n", encoding="utf-8")
    return [sys.executable, str(script)]


class TestRegistryAndTables:
    def test_registered_under_their_own_keys_next_to_the_manual_ones(self) -> None:
        adapters = registry()
        assert isinstance(adapters["factum-rs-library"], FactumLibraryAdapter)
        assert isinstance(adapters["gemino-library"], GeminoLibraryAdapter)
        assert isinstance(adapters["factum-rs"], FactumAdapter)
        assert isinstance(adapters["gemino"], GeminoAdapter)
        assert adapters["factum-rs-library"].mode is AdapterMode.AUTOMATED
        assert adapters["factum-rs"].mode is AdapterMode.MANUAL

    @pytest.mark.parametrize(
        ("library_key", "manual_key", "version"),
        [("factum-rs-library", "factum-rs", "2.6.0"), ("gemino-library", "gemino", "2.11.0")],
    )
    def test_same_protections_as_the_gui_table(
        self, library_key: str, manual_key: str, version: str
    ) -> None:
        library = table_for(library_key, version)
        manual = table_for(manual_key, version)
        assert library.protections == manual.protections
        assert library.mode is AdapterMode.AUTOMATED
        assert library.confirmed is False
        assert library.protections  # non-empty
        assert Support.SUPPORTED in library.protections.values()

    def test_display_names_say_library_path(self) -> None:
        assert "library path" in FactumLibraryAdapter.display_name
        assert "library path" in GeminoLibraryAdapter.display_name


class TestInterpret:
    def test_factum_valid_and_invalid(self) -> None:
        assert interpret(_record(_factum("valid")), FACTUM).verdict is Verdict.VALID
        assert interpret(_record(_factum("valid", "warn")), FACTUM).verdict is Verdict.VALID
        assert interpret(_record(_factum("invalid", "warn", "fail")), FACTUM).verdict is (
            Verdict.INVALID
        )

    def test_factum_verdict_contradicting_its_checks_is_an_error(self) -> None:
        for data in (_factum("valid", "fail"), _factum("invalid", "warn")):
            result = interpret(_record(data), FACTUM)
            assert result.verdict is Verdict.ERROR
            assert result.error is not None
            assert "does not follow" in result.error

    def test_gemino_status_maps_to_the_verdict(self) -> None:
        assert interpret(_record(_gemino("valid", "done")), GEMINO).verdict is Verdict.VALID
        assert interpret(_record(_gemino("invalid", "error_hash")), GEMINO).verdict is (
            Verdict.INVALID
        )
        assert interpret(_record(_gemino("valid", "error_hash")), GEMINO).verdict is Verdict.ERROR
        assert interpret(_record(_gemino("valid", "hashing")), GEMINO).verdict is Verdict.ERROR

    def test_wrong_library_or_version_is_an_error(self) -> None:
        for override in ({"library": "aff4-forensic"}, {"library_version": "9.9.9"}):
            data = {**_factum("valid"), **override}
            assert interpret(_record(data), FACTUM).verdict is Verdict.ERROR

    def test_missing_required_check_and_extra_keys_are_errors(self) -> None:
        data = _object(FACTUM, "valid", [_check("other", "completed")])
        assert interpret(_record(data), FACTUM).verdict is Verdict.ERROR
        assert interpret(_record({**_factum("valid"), "extra": 1}), FACTUM).verdict is Verdict.ERROR

    def test_error_exits_keep_the_harness_message(self) -> None:
        failed = _object(FACTUM, "error", [_check("verify_container_file", "error")])
        failed["error"] = "factum reports the format x"
        result = interpret(_record(failed, code=3), FACTUM)
        assert result.verdict is Verdict.ERROR
        assert result.error is not None
        assert "factum reports the format x" in result.error
        assert interpret(_record("not json", code=3), FACTUM).verdict is Verdict.ERROR
        assert interpret(_record(_factum("valid"), code=7), FACTUM).verdict is Verdict.ERROR

    def test_output_breaking_the_one_line_rule_is_an_error(self) -> None:
        two_lines = json.dumps(_factum("valid")) + "\nwarning"
        assert interpret(_record(two_lines), FACTUM).verdict is Verdict.ERROR

    def test_timeout_and_truncation_are_errors(self) -> None:
        base = _record(_factum("valid"))
        timed_out = CommandRecord(base.argv, None, "", False, 1, True, False)
        assert interpret(timed_out, FACTUM).verdict is Verdict.ERROR
        truncated = CommandRecord(base.argv, 0, base.output, True, 1, False, False)
        assert interpret(truncated, FACTUM).verdict is Verdict.ERROR


class TestAdapterRun:
    def test_run_records_the_library_path(self, tmp_path: Path) -> None:
        adapter = FactumLibraryAdapter(harness=_script(tmp_path, _factum("invalid", "fail")))
        work = tmp_path / "work"
        work.mkdir()
        outcome = adapter.run(b"container", PROFILE, workdir=work)
        assert outcome.verdict is Verdict.INVALID
        assert outcome.details["path"] == "library"
        assert "the GUI itself was not run" in outcome.details["measures"]
        assert outcome.details["library"] == "factum"
        assert outcome.exit_code == 0
        assert [c["name"] for c in outcome.checks] == ["verify_container_file", "code_0"]

    def test_error_exit_is_an_error_outcome_with_the_path(self, tmp_path: Path) -> None:
        failed = _object(GEMINO, "error", [_check("VerifyThread", "exception")])
        failed["error"] = "VerifyThread raised"
        adapter = GeminoLibraryAdapter(harness=_script(tmp_path, failed, code=3))
        work = tmp_path / "work"
        work.mkdir()
        outcome = adapter.run(b"container", PROFILE, workdir=work)
        assert outcome.verdict is Verdict.ERROR
        assert outcome.error is not None
        assert "VerifyThread raised" in outcome.error
        assert outcome.details["path"] == "library"

    def test_health_reports_a_missing_harness(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("COVERAGE_FACTUM_HARNESS", raising=False)
        monkeypatch.setenv("PATH", "")
        health = FactumLibraryAdapter().health()
        assert not health.ok
        assert "COVERAGE_FACTUM_HARNESS" in health.detail

    def test_health_follows_the_environment_variable(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        launcher = tmp_path / "launcher"
        launcher.write_text("#!/bin/sh\n", encoding="utf-8")
        launcher.chmod(0o755)
        monkeypatch.setenv("COVERAGE_GEMINO_HARNESS", str(launcher))
        assert GeminoLibraryAdapter().health().ok
