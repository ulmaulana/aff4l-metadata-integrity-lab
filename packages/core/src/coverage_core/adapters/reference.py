"""Adapter for the built-in reference verifier."""

import json
import time
from collections.abc import Sequence
from pathlib import Path

from coverage_core import __version__
from coverage_core.adapters.base import (
    AdapterHealth,
    AdapterOutcome,
    VerifierAdapter,
    truncate_output,
)
from coverage_core.capability import AdapterMode
from coverage_core.errors import ContainerRejected, OpenSSLUnavailable
from coverage_core.openssl import openssl_version
from coverage_core.profile import Profile
from coverage_core.results import Verdict
from coverage_core.verifier import VERIFIER_DISPLAY_NAME, VERIFIER_NAME, VerificationPolicy, verify
from coverage_core.zipio import read_container


class ReferenceAdapter(VerifierAdapter):
    key = VERIFIER_NAME
    display_name = VERIFIER_DISPLAY_NAME
    version = __version__
    mode = AdapterMode.AUTOMATED

    def health(self) -> AdapterHealth:
        try:
            return AdapterHealth(True, f"in-process; {openssl_version()}")
        except OpenSSLUnavailable as error:
            return AdapterHealth(False, str(error))

    def run(
        self,
        container: bytes,
        profile: Profile,
        *,
        workdir: Path,
        sandbox_prefix: Sequence[str] = (),
    ) -> AdapterOutcome:
        """Verify in-process; the policy requires the profile's digest algorithm."""
        started = time.monotonic()
        policy = VerificationPolicy(required_algorithms=frozenset({profile.hash_algorithm}))
        try:
            parsed = read_container(container)
        except ContainerRejected as error:
            return AdapterOutcome(
                verdict=Verdict.INVALID,
                output=f"container rejected: {error}",
                exit_code=0,
                duration_ms=int((time.monotonic() - started) * 1000),
                checks=({"kind": "structure", "outcome": "invalid", "detail": str(error)},),
                sandboxed=bool(sandbox_prefix),
            )
        report = verify(parsed, policy, workdir=workdir, sandbox_prefix=sandbox_prefix)
        output, truncated = truncate_output(json.dumps(report.to_dict(), indent=2))
        return AdapterOutcome(
            verdict=Verdict.VALID if report.valid else Verdict.INVALID,
            output=output,
            output_truncated=truncated,
            exit_code=0,
            duration_ms=int((time.monotonic() - started) * 1000),
            commands=report.commands,
            checks=tuple(check.to_dict() for check in report.checks),
            signature_forms=tuple(form.value for form in report.signature_forms),
            openssl_version=report.openssl_version,
            sandboxed=bool(sandbox_prefix),
            details={"policy": report.policy.to_dict(), "notes": list(report.notes)},
        )
