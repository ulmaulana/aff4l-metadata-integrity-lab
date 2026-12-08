"""Adapters for the library-path measurements of factum-rs and Gemino (ADR 0010).

factum 2.6.0 and Gemino 2.11.0 verify AFF4-L containers only from their GUIs.
Each has a harness (`tools/factum-harness`, `tools/gemino-harness`) that calls,
unmodified and with the arguments the GUI passes, the routine the GUI invokes,
and prints one JSON object with the same six keys as `tools/aff4-forensic-harness`.

These adapters measure that routine, not the GUI. They are registered under
their own verifier keys (`factum-rs-library`, `gemino-library`), so a result is
never mixed with a manual result recorded from the GUI, and every outcome
carries `details["path"] == "library"` and the description of what was called.

Like the aff4-forensic adapter, an adapter only checks that the output follows
the contract and takes the verdict from it. Contract checks beyond the common
ones are what the harness writes for its verdict, so a contradiction between
the verdict and the recorded checks is an Error, never a guess:

- factum: verdict invalid exactly when a check has the outcome "fail";
- Gemino: verdict valid for the status "done" and invalid for "error_hash" of
  the check "VerifyThread".
"""

import os
import shutil
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from coverage_core.adapters.aff4_forensic import (
    EXIT_LIBRARY_ERROR,
    EXIT_RAN,
    EXIT_USAGE_OR_IO,
    HarnessContractError,
    HarnessReport,
    Interpretation,
    parse_harness_output,
    parse_report,
)
from coverage_core.adapters.base import AdapterHealth, AdapterOutcome, VerifierAdapter
from coverage_core.capability import AdapterMode
from coverage_core.limits import VERIFIER_TIMEOUT_SECONDS
from coverage_core.process import CommandRecord, run_process
from coverage_core.profile import Profile
from coverage_core.results import Verdict

CONTAINER_FILE = "container.aff4"
PATH_LIBRARY = "library"


@dataclass(frozen=True, slots=True)
class HarnessSpec:
    """What distinguishes one library-path harness from another."""

    key: str
    display_name: str
    version: str
    library: str
    library_version: str
    env_var: str
    binary_name: str
    required_check: str
    """The check that proves the routine ran; its outcome is read by `expected_verdict`."""
    measures: str
    """One sentence for the manifest: which routine was called."""
    expected_verdict: Callable[[HarnessReport], Verdict | None]
    """The verdict the recorded checks imply, or None when they do not imply one."""


def _factum_verdict(report: HarnessReport) -> Verdict | None:
    call = [c for c in report.checks if c["name"] == "verify_container_file"]
    if len(call) != 1 or call[0]["outcome"] != "completed":
        return None
    failed = any(check["outcome"] == "fail" for check in report.checks)
    return Verdict.INVALID if failed else Verdict.VALID


def _gemino_verdict(report: HarnessReport) -> Verdict | None:
    for check in report.checks:
        if check["name"] == "VerifyThread":
            return {"done": Verdict.VALID, "error_hash": Verdict.INVALID}.get(check["outcome"])
    return None


FACTUM = HarnessSpec(
    key="factum-rs-library",
    display_name="factum-rs (library path)",
    version="2.6.0",
    library="factum",
    library_version="2.6.0",
    env_var="COVERAGE_FACTUM_HARNESS",
    binary_name="factum-harness",
    required_check="verify_container_file",
    measures=(
        "factum::Factum::verify_container_file, the routine behind Case > Verify Container "
        "in the GUI, called as the GUI worker calls it; the GUI itself was not run"
    ),
    expected_verdict=_factum_verdict,
)

GEMINO = HarnessSpec(
    key="gemino-library",
    display_name="Gemino (library path)",
    version="2.11.0",
    library="gemino",
    library_version="2.11.0",
    env_var="COVERAGE_GEMINO_HARNESS",
    binary_name="gemino-harness",
    required_check="VerifyThread",
    measures=(
        "number_of_items, GetSummaryThread.run and VerifyThread.run, the routines behind "
        "Tools > Verify AFF4-L Container, called without a window; the GUI itself was not run"
    ),
    expected_verdict=_gemino_verdict,
)


def _check_ran(report: HarnessReport, spec: HarnessSpec) -> None:
    """Consistency of an exit-0 object with the contract."""
    if report.library != spec.library or report.library_version != spec.library_version:
        raise HarnessContractError(
            f"the harness wraps {report.library} {report.library_version}, "
            f"not {spec.library} {spec.library_version}"
        )
    if report.verdict is Verdict.ERROR or report.error is not None:
        raise HarnessContractError("exit code 0 with verdict error")
    if not report.checks or all(c["name"] != spec.required_check for c in report.checks):
        raise HarnessContractError(f"no {spec.required_check} check")
    implied = spec.expected_verdict(report)
    if implied is not report.verdict:
        raise HarnessContractError(
            f"verdict {report.verdict.value} does not follow from the recorded checks"
        )


def _last_line_report(output: str) -> HarnessReport | None:
    """For an error exit only: the object on the last line, for its error text."""
    lines = [line for line in output.splitlines() if line.strip()]
    if not lines:
        return None
    try:
        return parse_report(lines[-1])
    except HarnessContractError:
        return None


def interpret(record: CommandRecord, spec: HarnessSpec) -> Interpretation:
    """Map one harness execution to a verdict, strictly per the contract."""
    if record.timed_out:
        return Interpretation(Verdict.ERROR, None, "the harness timed out")
    if record.output_truncated:
        return Interpretation(Verdict.ERROR, None, "the harness output exceeded 64 KiB")
    code = record.exit_code
    if code == EXIT_RAN:
        try:
            report = parse_harness_output(record.output)
            _check_ran(report, spec)
        except HarnessContractError as error:
            return Interpretation(
                Verdict.ERROR, None, f"exit code 0, output breaks the contract: {error}"
            )
        return Interpretation(report.verdict, report, None)
    if code in (EXIT_USAGE_OR_IO, EXIT_LIBRARY_ERROR):
        cause = (
            "usage or I/O error" if code == EXIT_USAGE_OR_IO else "the library reported an error"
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


class LibraryHarnessAdapter(VerifierAdapter):
    """One verifier measured through its library-path harness."""

    mode = AdapterMode.AUTOMATED
    spec: HarnessSpec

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
        binary = os.environ.get(self.spec.env_var) or shutil.which(self.spec.binary_name)
        return None if binary is None else (binary,)

    def health(self) -> AdapterHealth:
        command = self._command()
        if command is None:
            return AdapterHealth(
                False,
                f"{self.spec.binary_name} not found: set {self.spec.env_var} or put it on PATH",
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
                f"{self.spec.binary_name} not found: set {self.spec.env_var} or put it on PATH",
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
        result = interpret(record, self.spec)
        report = result.report
        details: dict[str, Any] = {"path": PATH_LIBRARY, "measures": self.spec.measures}
        if report is not None:
            details |= {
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


class FactumLibraryAdapter(LibraryHarnessAdapter):
    spec = FACTUM
    key = FACTUM.key
    display_name = FACTUM.display_name
    version = FACTUM.version


class GeminoLibraryAdapter(LibraryHarnessAdapter):
    spec = GEMINO
    key = GEMINO.key
    display_name = GEMINO.display_name
    version = GEMINO.version
