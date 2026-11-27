"""The adapter contract every verifier sits behind (PRD F6).

An adapter runs one verifier once on one container and reports what the
verifier said. It never interprets a verdict beyond the verifier's own report
and never changes how the verifier works.
"""

from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar, Self

from coverage_core.capability import AdapterMode, CapabilityTable, table_for
from coverage_core.process import CommandRecord, truncate_text
from coverage_core.profile import Profile
from coverage_core.results import Verdict


def command_to_dict(command: CommandRecord) -> dict[str, Any]:
    return {
        "argv": list(command.argv),
        "exit_code": command.exit_code,
        "output": command.output,
        "output_truncated": command.output_truncated,
        "duration_ms": command.duration_ms,
        "timed_out": command.timed_out,
        "sandboxed": command.sandboxed,
    }


def command_from_dict(data: Mapping[str, Any]) -> CommandRecord:
    return CommandRecord(
        argv=tuple(str(part) for part in data["argv"]),
        exit_code=None if data["exit_code"] is None else int(data["exit_code"]),
        output=str(data["output"]),
        output_truncated=bool(data["output_truncated"]),
        duration_ms=int(data["duration_ms"]),
        timed_out=bool(data["timed_out"]),
        sandboxed=bool(data["sandboxed"]),
    )


truncate_output = truncate_text


@dataclass(frozen=True, slots=True)
class AdapterOutcome:
    """What one verifier execution produced. Serializable for the runner protocol."""

    verdict: Verdict
    output: str
    output_truncated: bool = False
    exit_code: int | None = None
    duration_ms: int = 0
    commands: tuple[CommandRecord, ...] = ()
    checks: tuple[Mapping[str, Any], ...] = ()
    signature_forms: tuple[str, ...] = ()
    openssl_version: str | None = None
    sandboxed: bool = False
    error: str | None = None
    details: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "verdict": self.verdict.value,
            "output": self.output,
            "output_truncated": self.output_truncated,
            "exit_code": self.exit_code,
            "duration_ms": self.duration_ms,
            "commands": [command_to_dict(c) for c in self.commands],
            "checks": [dict(c) for c in self.checks],
            "signature_forms": list(self.signature_forms),
            "openssl_version": self.openssl_version,
            "sandboxed": self.sandboxed,
            "error": self.error,
            "details": dict(self.details),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        return cls(
            verdict=Verdict(data["verdict"]),
            output=str(data["output"]),
            output_truncated=bool(data["output_truncated"]),
            exit_code=None if data["exit_code"] is None else int(data["exit_code"]),
            duration_ms=int(data["duration_ms"]),
            commands=tuple(command_from_dict(c) for c in data["commands"]),
            checks=tuple(dict(c) for c in data["checks"]),
            signature_forms=tuple(str(f) for f in data["signature_forms"]),
            openssl_version=data["openssl_version"],
            sandboxed=bool(data["sandboxed"]),
            error=data["error"],
            details=dict(data.get("details", {})),
        )

    @classmethod
    def failure(cls, message: str, *, duration_ms: int = 0, sandboxed: bool = False) -> Self:
        """The verifier could not produce a verdict (crash, timeout, unparseable output)."""
        return cls(
            verdict=Verdict.ERROR,
            output=message,
            duration_ms=duration_ms,
            sandboxed=sandboxed,
            error=message,
        )


@dataclass(frozen=True, slots=True)
class AdapterHealth:
    ok: bool
    detail: str


class VerifierAdapter(ABC):
    """One verifier version behind the lab's contract."""

    key: ClassVar[str]
    display_name: ClassVar[str]
    version: ClassVar[str]
    mode: ClassVar[AdapterMode]

    @property
    def capabilities(self) -> CapabilityTable:
        return table_for(self.key, self.version)

    @abstractmethod
    def health(self) -> AdapterHealth:
        """Whether the verifier can be run here right now."""

    def run(
        self,
        container: bytes,
        profile: Profile,
        *,
        workdir: Path,
        sandbox_prefix: Sequence[str] = (),
    ) -> AdapterOutcome:
        """Run the verifier once. Automated adapters override this."""
        raise NotImplementedError(f"{self.key} is a manual verifier")


class ManualAdapter(VerifierAdapter):
    """A verifier the examiner runs by hand; results are recorded through a form."""

    mode = AdapterMode.MANUAL

    def health(self) -> AdapterHealth:
        return AdapterHealth(True, "manual verifier: results are recorded by hand")

    def record(
        self, verdict: Verdict, *, tool_version: str, note: str, evidence_sha256: str | None
    ) -> AdapterOutcome:
        """The outcome of a manually recorded run."""
        output, truncated = truncate_output(note)
        return AdapterOutcome(
            verdict=verdict,
            output=output,
            output_truncated=truncated,
            details={
                "manual": True,
                "tool_version": tool_version,
                "evidence_sha256": evidence_sha256,
            },
        )
