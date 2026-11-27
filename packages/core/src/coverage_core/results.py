"""Run results and how a verifier verdict becomes one (PRD section 5)."""

from enum import StrEnum


class Verdict(StrEnum):
    """What a verifier reported about a whole container."""

    VALID = "valid"
    INVALID = "invalid"
    ERROR = "error"


class Result(StrEnum):
    """The four results of a non-baseline run."""

    DETECTED = "detected"
    MISSED = "missed"
    ERROR = "error"
    NOT_SUPPORTED = "not_supported"

    @property
    def label(self) -> str:
        return {
            "detected": "Detected",
            "missed": "Missed",
            "error": "Error",
            "not_supported": "Not supported",
        }[self.value]


class Support(StrEnum):
    """Whether a verifier implements the protection that covers an element."""

    SUPPORTED = "supported"
    NOT_SUPPORTED = "not_supported"
    UNKNOWN = "unknown"


def classify(verdict: Verdict, support: Support) -> Result:
    """Turn a verifier verdict on a mutated container into a result.

    Not supported comes from the capability table, never from the output. When
    the table does not yet say (UNKNOWN), the reported verdict is recorded and
    the run is flagged as resting on an unconfirmed capability.
    """
    if support is Support.NOT_SUPPORTED:
        return Result.NOT_SUPPORTED
    if verdict is Verdict.ERROR:
        return Result.ERROR
    return Result.DETECTED if verdict is Verdict.INVALID else Result.MISSED
