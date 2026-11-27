"""Adapter for aff4-forensic 0.1.2, run through tools/aff4-forensic-harness.

The harness calls `aff4_forensic::audit_image` once and prints one JSON object
(docs/verifiers/aff4-forensic-0.1.2.md, "Invocation"). This adapter only checks
that the output follows that contract and takes the verdict from it:

- exit 0 and a contract-conforming object with verdict "valid" or "invalid":
  that verdict;
- anything else (exit 2 or 3, another exit code, a timeout, truncated, missing
  or extra output, or an object that breaks the contract): Error, with the
  reason in `error`.

Findings are copied into the checks unchanged; they are never reinterpreted.
"""

import json
import os
import shutil
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from coverage_core.adapters.base import AdapterHealth, AdapterOutcome, VerifierAdapter
from coverage_core.capability import AdapterMode
from coverage_core.limits import VERIFIER_TIMEOUT_SECONDS
from coverage_core.process import CommandRecord, run_process
from coverage_core.profile import Profile
from coverage_core.results import Verdict

HARNESS_ENV = "COVERAGE_AFF4_FORENSIC_HARNESS"
HARNESS_NAME = "aff4-forensic-harness"
CONTAINER_FILE = "container.aff4"
LIBRARY = "aff4-forensic"
LIBRARY_VERSION = "0.1.2"

EXIT_RAN = 0
EXIT_USAGE_OR_IO = 2
EXIT_LIBRARY_ERROR = 3

AUDIT_CHECK = "audit_image"
CONTRACT_KEYS = frozenset(
    {"harness_version", "library", "library_version", "verdict", "checks", "error"}
)
CHECK_KEYS = frozenset({"name", "outcome", "detail"})


class HarnessContractError(ValueError):
    """The harness output does not follow the documented JSON contract."""


@dataclass(frozen=True, slots=True)
class HarnessReport:
    """One parsed harness object."""

    harness_version: str
    library: str
    library_version: str
    verdict: Verdict
    checks: tuple[Mapping[str, str], ...]
    error: str | None


@dataclass(frozen=True, slots=True)
class Interpretation:
    """The verdict an adapter run takes from one harness execution."""

    verdict: Verdict
    report: HarnessReport | None
    error: str | None


def _string(data: Mapping[str, Any], key: str) -> str:
    value = data[key]
    if not isinstance(value, str):
        raise HarnessContractError(f"{key} is not a string")
    return value


def _check(item: object) -> Mapping[str, str]:
    if not isinstance(item, dict):
        raise HarnessContractError("a check is not an object")
    if set(item) != CHECK_KEYS:
        raise HarnessContractError(f"a check has the keys {sorted(item)}")
    return {key: _string(item, key) for key in sorted(CHECK_KEYS)}


def parse_report(text: str) -> HarnessReport:
    """Parse one JSON object that follows the harness contract, and nothing else."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError as error:
        raise HarnessContractError(f"not JSON ({error.msg})") from None
    if not isinstance(data, dict):
        raise HarnessContractError("the JSON value is not an object")
    if set(data) != CONTRACT_KEYS:
        raise HarnessContractError(f"the object has the keys {sorted(data)}")
    raw_verdict = _string(data, "verdict")
    try:
        verdict = Verdict(raw_verdict)
    except ValueError:
        raise HarnessContractError(f"unknown verdict {raw_verdict!r}") from None
    checks = data["checks"]
    if not isinstance(checks, list):
        raise HarnessContractError("checks is not an array")
    message = data["error"]
    if message is not None and not isinstance(message, str):
        raise HarnessContractError("error is neither null nor a string")
    return HarnessReport(
        harness_version=_string(data, "harness_version"),
        library=_string(data, "library"),
        library_version=_string(data, "library_version"),
        verdict=verdict,
        checks=tuple(_check(item) for item in checks),
        error=message,
    )


def parse_harness_output(output: str) -> HarnessReport:
    """The whole captured output must be exactly one line holding one object."""
    text = output.removesuffix("\n").removesuffix("\r")
    if not text.strip():
        raise HarnessContractError("no output")
    if "\n" in text:
        raise HarnessContractError("more than one line of output")
    return parse_report(text)


def _check_ran(report: HarnessReport) -> None:
    """Consistency of an exit-0 object with the contract."""
    if report.library != LIBRARY or report.library_version != LIBRARY_VERSION:
        raise HarnessContractError(
            f"the harness wraps {report.library} {report.library_version}, "
            f"not {LIBRARY} {LIBRARY_VERSION}"
        )
    if report.verdict is Verdict.ERROR or report.error is not None:
        raise HarnessContractError("exit code 0 with verdict error")
    if not report.checks:
        raise HarnessContractError("no checks")
    first, rest = report.checks[0], report.checks[1:]
    if first["name"] != AUDIT_CHECK or first["outcome"] != "completed":
        raise HarnessContractError("the first check is not a completed audit_image")
    if any(check["outcome"] != "finding" for check in rest):
        raise HarnessContractError("a check after audit_image is not a finding")
    findings = len(rest)
    if (report.verdict is Verdict.VALID) != (findings == 0):
        raise HarnessContractError(f"verdict {report.verdict.value} with {findings} finding(s)")


def _last_line_report(output: str) -> HarnessReport | None:
    """For an error exit only: the object on the last line, for its error text."""
    lines = [line for line in output.splitlines() if line.strip()]
    if not lines:
        return None
    try:
        return parse_report(lines[-1])
    except HarnessContractError:
        return None


def interpret(record: CommandRecord) -> Interpretation:
    """Map one harness execution to a verdict, strictly per the contract."""
    if record.timed_out:
        return Interpretation(Verdict.ERROR, None, "the harness timed out")
    if record.output_truncated:
        return Interpretation(Verdict.ERROR, None, "the harness output exceeded 64 KiB")
    code = record.exit_code
    if code == EXIT_RAN:
        try:
            report = parse_harness_output(record.output)
            _check_ran(report)
        except HarnessContractError as error:
            return Interpretation(
                Verdict.ERROR, None, f"exit code 0, output breaks the contract: {error}"
            )
        return Interpretation(report.verdict, report, None)
    if code in (EXIT_USAGE_OR_IO, EXIT_LIBRARY_ERROR):
        cause = (
            "usage or I/O error" if code == EXIT_USAGE_OR_IO else "the library returned an error"
        )
        last = _last_line_report(record.output)
        if last is None:
            return Interpretation(
                Verdict.ERROR, None, f"exit code {code} ({cause}), no contract object"
            )
        return Interpretation(
            Verdict.ERROR, last, f"exit code {code} ({cause}): {last.error or 'no message'}"
        )
    return Interpretation(Verdict.ERROR, None, f"unexpected exit code {code}")


def resolve_harness() -> str | None:
    """The harness binary: COVERAGE_AFF4_FORENSIC_HARNESS, else on PATH."""
    configured = os.environ.get(HARNESS_ENV)
    if configured:
        return configured
    return shutil.which(HARNESS_NAME)


class Aff4ForensicAdapter(VerifierAdapter):
    key = "aff4-forensic"
    display_name = "aff4-forensic"
    version = LIBRARY_VERSION
    mode = AdapterMode.AUTOMATED

    def __init__(
        self,
        harness: Sequence[str] | None = None,
        *,
        timeout: float = VERIFIER_TIMEOUT_SECONDS,
    ) -> None:
        """`harness` overrides the command (argv prefix); by default it is resolved per run."""
        self._harness = tuple(harness) if harness is not None else None
        self._timeout = timeout

    def _command(self) -> tuple[str, ...] | None:
        if self._harness is not None:
            return self._harness
        binary = resolve_harness()
        return None if binary is None else (binary,)

    def health(self) -> AdapterHealth:
        command = self._command()
        if command is None:
            return AdapterHealth(
                False, f"{HARNESS_NAME} not found: set {HARNESS_ENV} or put it on PATH"
            )
        binary = Path(command[0])
        if not binary.is_file():
            return AdapterHealth(False, f"{binary} is not a file")
        if not os.access(binary, os.X_OK):
            return AdapterHealth(False, f"{binary} is not executable")
        return AdapterHealth(True, f"harness at {binary}")

    def run(
        self,
        container: bytes,
        profile: Profile,
        *,
        workdir: Path,
        sandbox_prefix: Sequence[str] = (),
    ) -> AdapterOutcome:
        """Run the harness once on the container; the profile does not change the call."""
        command = self._command()
        if command is None:
            return AdapterOutcome.failure(
                f"{HARNESS_NAME} not found: set {HARNESS_ENV} or put it on PATH",
                sandboxed=bool(sandbox_prefix),
            )
        path = workdir / CONTAINER_FILE
        path.write_bytes(container)
        record = run_process(
            [*command, str(path)],
            workdir=workdir,
            timeout=self._timeout,
            sandbox_prefix=sandbox_prefix,
        )
        result = interpret(record)
        report = result.report
        details: dict[str, Any] = {}
        if report is not None:
            details = {
                "harness_version": report.harness_version,
                "library": report.library,
                "library_version": report.library_version,
            }
        return AdapterOutcome(
            verdict=result.verdict,
            output=record.output,
            output_truncated=record.output_truncated,
            exit_code=record.exit_code,
            duration_ms=record.duration_ms,
            commands=(record,),
            checks=report.checks if report is not None else (),
            sandboxed=record.sandboxed,
            error=result.error,
            details=details,
        )
