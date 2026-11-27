"""Executing runs and recording their manifests (PRD F7).

A run is one verifier executed once on one mutated container. Its manifest
records everything needed to trace the result: specification revision,
container digests, the mutation recipe, the verifier and its version, the
OpenSSL version, the commands with exit codes and captured output (truncated at
64 KiB), the duration and the result.
"""

import datetime as dt
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, Self

from coverage_core.adapters.base import (
    AdapterOutcome,
    ManualAdapter,
    VerifierAdapter,
    command_from_dict,
    command_to_dict,
)
from coverage_core.capability import AdapterMode
from coverage_core.digests import container_digest
from coverage_core.errors import OpenSSLUnavailable
from coverage_core.mutations import CATALOG, MutationId, Recipe
from coverage_core.openssl import openssl_version
from coverage_core.process import CommandRecord, fresh_workdir
from coverage_core.profile import Profile
from coverage_core.results import Result, Support, Verdict, classify
from coverage_core.spec import SPEC_REVISION

MANIFEST_VERSION = 1


@dataclass(frozen=True, slots=True)
class RunManifest:
    spec_revision: str
    mutation: MutationId
    recipe: Mapping[str, Any]
    recipe_digest: str
    source_digest: str
    container_digest: str
    verifier: str
    verifier_name: str
    verifier_version: str
    mode: AdapterMode
    profile: Profile
    capability_confirmed: bool
    support: Support | None
    verdict: Verdict
    result: Result | None
    baseline_verdict: Verdict | None
    openssl_version: str | None
    commands: tuple[CommandRecord, ...]
    exit_code: int | None
    output: str
    output_truncated: bool
    duration_ms: int
    sandboxed: bool
    manual: bool
    signature_forms: tuple[str, ...]
    checks: tuple[Mapping[str, Any], ...]
    details: Mapping[str, Any]
    error: str | None
    started_at: dt.datetime
    finished_at: dt.datetime
    manifest_version: int = MANIFEST_VERSION
    imported: bool = False

    @property
    def is_baseline(self) -> bool:
        return self.mutation is MutationId.M12

    def to_dict(self) -> dict[str, Any]:
        return {
            "manifest_version": self.manifest_version,
            "spec_revision": self.spec_revision,
            "mutation": self.mutation.value,
            "recipe": dict(self.recipe),
            "recipe_digest": self.recipe_digest,
            "source_digest": self.source_digest,
            "container_digest": self.container_digest,
            "verifier": self.verifier,
            "verifier_name": self.verifier_name,
            "verifier_version": self.verifier_version,
            "mode": self.mode.value,
            "profile": self.profile.to_dict(),
            "capability_confirmed": self.capability_confirmed,
            "support": self.support.value if self.support else None,
            "verdict": self.verdict.value,
            "result": self.result.value if self.result else None,
            "baseline_verdict": self.baseline_verdict.value if self.baseline_verdict else None,
            "openssl_version": self.openssl_version,
            "commands": [command_to_dict(c) for c in self.commands],
            "exit_code": self.exit_code,
            "output": self.output,
            "output_truncated": self.output_truncated,
            "duration_ms": self.duration_ms,
            "sandboxed": self.sandboxed,
            "manual": self.manual,
            "signature_forms": list(self.signature_forms),
            "checks": [dict(c) for c in self.checks],
            "details": dict(self.details),
            "error": self.error,
            "started_at": self.started_at.isoformat(),
            "finished_at": self.finished_at.isoformat(),
            "imported": self.imported,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        return cls(
            manifest_version=int(data["manifest_version"]),
            spec_revision=str(data["spec_revision"]),
            mutation=MutationId(data["mutation"]),
            recipe=dict(data["recipe"]),
            recipe_digest=str(data["recipe_digest"]),
            source_digest=str(data["source_digest"]),
            container_digest=str(data["container_digest"]),
            verifier=str(data["verifier"]),
            verifier_name=str(data["verifier_name"]),
            verifier_version=str(data["verifier_version"]),
            mode=AdapterMode(data["mode"]),
            profile=Profile.from_dict(data["profile"]),
            capability_confirmed=bool(data["capability_confirmed"]),
            support=Support(data["support"]) if data["support"] else None,
            verdict=Verdict(data["verdict"]),
            result=Result(data["result"]) if data["result"] else None,
            baseline_verdict=Verdict(data["baseline_verdict"])
            if data["baseline_verdict"]
            else None,
            openssl_version=data["openssl_version"],
            commands=tuple(command_from_dict(c) for c in data["commands"]),
            exit_code=data["exit_code"],
            output=str(data["output"]),
            output_truncated=bool(data["output_truncated"]),
            duration_ms=int(data["duration_ms"]),
            sandboxed=bool(data["sandboxed"]),
            manual=bool(data["manual"]),
            signature_forms=tuple(data["signature_forms"]),
            checks=tuple(dict(c) for c in data["checks"]),
            details=dict(data["details"]),
            error=data["error"],
            started_at=dt.datetime.fromisoformat(data["started_at"]),
            finished_at=dt.datetime.fromisoformat(data["finished_at"]),
            imported=bool(data.get("imported", False)),
        )


class ImportRejected(ValueError):
    """A manifest produced outside the service cannot be attached to a run."""


@dataclass(frozen=True, slots=True)
class ImportTarget:
    """What the service knows about the run an imported manifest claims to be."""

    recipe: Recipe
    mutated_digest: str
    profile: Profile


def accept_imported_manifest(
    data: Mapping[str, Any], target: ImportTarget, adapters: Mapping[str, VerifierAdapter]
) -> RunManifest:
    """Check a manifest made by the CLI elsewhere and re-classify it here (ADR 0006).

    The manifest must describe exactly this run: the same recipe, source and
    mutated container digests, profile and specification revision, and a
    verifier version the service knows. Only the verifier's own report (its
    verdict, commands, output and checks) is taken from the file; support and
    result are computed again from the service's capability table, so an
    imported file cannot claim a result of its own.
    """
    try:
        claimed = RunManifest.from_dict(data)
    except (KeyError, ValueError, TypeError) as error:
        raise ImportRejected(f"not a run manifest: {error}") from error
    recipe = target.recipe
    checks = [
        (claimed.spec_revision == SPEC_REVISION, "the specification revision differs"),
        (claimed.mutation is recipe.mutation, "the mutation differs"),
        (claimed.recipe_digest == recipe.digest, "the recipe digest differs"),
        (claimed.source_digest == recipe.source_digest, "the source digest differs"),
        (claimed.container_digest == target.mutated_digest, "the mutated container differs"),
        (claimed.profile == target.profile, "the profile differs"),
    ]
    for ok, reason in checks:
        if not ok:
            raise ImportRejected(reason)
    adapter = adapters.get(claimed.verifier)
    if adapter is None or adapter.version != claimed.verifier_version:
        raise ImportRejected(
            f"no adapter for {claimed.verifier} {claimed.verifier_version} in this service"
        )
    if adapter.mode is not AdapterMode.AUTOMATED or claimed.manual:
        raise ImportRejected("only automated runs can be imported")
    outcome = AdapterOutcome(
        verdict=claimed.verdict,
        output=claimed.output,
        output_truncated=claimed.output_truncated,
        exit_code=claimed.exit_code,
        duration_ms=claimed.duration_ms,
        commands=claimed.commands,
        checks=claimed.checks,
        signature_forms=claimed.signature_forms,
        openssl_version=claimed.openssl_version,
        sandboxed=claimed.sandboxed,
        error=claimed.error,
        details=claimed.details,
    )
    manifest = build_manifest(
        adapter,
        recipe,
        target.mutated_digest,
        target.profile,
        outcome,
        started_at=claimed.started_at,
        finished_at=claimed.finished_at,
    )
    return replace(manifest, imported=True)


def build_manifest(
    adapter: VerifierAdapter,
    recipe: Recipe,
    mutated_digest: str,
    profile: Profile,
    outcome: AdapterOutcome,
    *,
    started_at: dt.datetime,
    finished_at: dt.datetime,
) -> RunManifest:
    """Classify an outcome and assemble the manifest."""
    table = adapter.capabilities
    if recipe.mutation is MutationId.M12:
        support: Support | None = None
        result: Result | None = None
        baseline: Verdict | None = outcome.verdict
    else:
        support = table.support_for(CATALOG[recipe.mutation].covering(profile))
        result = classify(outcome.verdict, support)
        baseline = None
    return RunManifest(
        spec_revision=SPEC_REVISION,
        mutation=recipe.mutation,
        recipe=recipe.to_dict(),
        recipe_digest=recipe.digest,
        source_digest=recipe.source_digest,
        container_digest=mutated_digest,
        verifier=adapter.key,
        verifier_name=adapter.display_name,
        verifier_version=adapter.version,
        mode=adapter.mode,
        profile=profile,
        capability_confirmed=table.confirmed,
        support=support,
        verdict=outcome.verdict,
        result=result,
        baseline_verdict=baseline,
        openssl_version=outcome.openssl_version,
        commands=outcome.commands,
        exit_code=outcome.exit_code,
        output=outcome.output,
        output_truncated=outcome.output_truncated,
        duration_ms=outcome.duration_ms,
        sandboxed=outcome.sandboxed,
        manual=adapter.mode is AdapterMode.MANUAL,
        signature_forms=outcome.signature_forms,
        checks=outcome.checks,
        details=outcome.details,
        error=outcome.error,
        started_at=started_at,
        finished_at=finished_at,
    )


def _environment_openssl() -> str | None:
    try:
        return openssl_version()
    except OpenSSLUnavailable:
        return None


def execute_run(
    adapter: VerifierAdapter,
    recipe: Recipe,
    mutated: bytes,
    profile: Profile,
    *,
    sandbox_prefix: Sequence[str] = (),
) -> RunManifest:
    """Run an automated adapter in a fresh directory and record the manifest.

    Any exception from the adapter becomes an Error result with its message;
    nothing is retried or reinterpreted.
    """
    if adapter.mode is not AdapterMode.AUTOMATED:
        raise ValueError(f"{adapter.key} is a manual verifier")
    started_at = dt.datetime.now(dt.UTC)
    started = time.monotonic()
    try:
        with fresh_workdir() as workdir:
            outcome = adapter.run(mutated, profile, workdir=workdir, sandbox_prefix=sandbox_prefix)
    except Exception as error:  # any adapter failure becomes an Error result
        outcome = AdapterOutcome.failure(
            f"{type(error).__name__}: {error}",
            duration_ms=int((time.monotonic() - started) * 1000),
            sandboxed=bool(sandbox_prefix),
        )
    if outcome.openssl_version is None:
        # PRD F7 records the OpenSSL version of the environment for every run.
        outcome = replace(outcome, openssl_version=_environment_openssl())
    return build_manifest(
        adapter,
        recipe,
        container_digest(mutated),
        profile,
        outcome,
        started_at=started_at,
        finished_at=dt.datetime.now(dt.UTC),
    )


def record_manual_run(
    adapter: ManualAdapter,
    recipe: Recipe,
    mutated_digest: str,
    profile: Profile,
    *,
    verdict: Verdict,
    tool_version: str,
    note: str,
    evidence_sha256: str | None,
    started_at: dt.datetime,
) -> RunManifest:
    """The manifest of a result an examiner recorded by hand."""
    outcome = adapter.record(
        verdict, tool_version=tool_version, note=note, evidence_sha256=evidence_sha256
    )
    return build_manifest(
        adapter,
        recipe,
        mutated_digest,
        profile,
        outcome,
        started_at=started_at,
        finished_at=dt.datetime.now(dt.UTC),
    )
