"""Importing manifests made by the CLI outside the service (ADR 0006)."""

import json
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from coverage_core.adapters import ReferenceAdapter, registry
from coverage_core.adapters.base import AdapterOutcome
from coverage_core.export import CSV_COLUMNS, to_csv
from coverage_core.mutations import MutationId, MutationRequest, mutate
from coverage_core.profile import Profile
from coverage_core.results import Result, Support, Verdict
from coverage_core.runs import (
    ImportRejected,
    ImportTarget,
    RunManifest,
    accept_imported_manifest,
    execute_run,
)
from coverage_core.spec import HashAlgorithm, SignatureForm

PROFILE = Profile(HashAlgorithm.SHA256, SignatureForm.RAW)


def _exported(raw_source: bytes, mutation: MutationId) -> tuple[dict[str, Any], ImportTarget]:
    result = mutate(MutationRequest(mutation, PROFILE), raw_source)
    manifest = execute_run(ReferenceAdapter(), result.recipe, result.data, PROFILE)
    data = json.loads(json.dumps(manifest.to_dict()))
    return data, ImportTarget(result.recipe, result.digest, PROFILE)


def test_matching_manifest_is_accepted_and_marked(raw_source: bytes) -> None:
    data, target = _exported(raw_source, MutationId.M1)
    accepted = accept_imported_manifest(data, target, registry())
    assert accepted.imported
    assert accepted.result is Result.DETECTED
    assert accepted.verdict is Verdict.INVALID
    assert accepted.to_dict()["imported"] is True
    assert RunManifest.from_dict(accepted.to_dict()) == accepted


def test_result_is_recomputed_not_taken_from_the_file(raw_source: bytes) -> None:
    data, target = _exported(raw_source, MutationId.M1)
    data["result"] = "missed"
    data["support"] = "not_supported"
    accepted = accept_imported_manifest(data, target, registry())
    assert accepted.result is Result.DETECTED
    assert accepted.support is Support.SUPPORTED


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        ("recipe_digest", "0" * 64, "recipe digest"),
        ("source_digest", "0" * 64, "source digest"),
        ("container_digest", "0" * 64, "mutated container"),
        ("spec_revision", "another draft", "specification revision"),
        ("verifier_version", "9.9.9", "no adapter"),
        ("mutation", "M2", "mutation"),
    ],
)
def test_mismatching_manifest_is_rejected(
    raw_source: bytes, field: str, value: str, reason: str
) -> None:
    data, target = _exported(raw_source, MutationId.M1)
    data[field] = value
    with pytest.raises(ImportRejected, match=reason):
        accept_imported_manifest(data, target, registry())


def test_profile_must_match(raw_source: bytes) -> None:
    data, target = _exported(raw_source, MutationId.M1)
    other = replace(target, profile=Profile(HashAlgorithm.SHA512, SignatureForm.RAW))
    with pytest.raises(ImportRejected, match="profile"):
        accept_imported_manifest(data, other, registry())


def test_manual_and_malformed_manifests_are_rejected(raw_source: bytes) -> None:
    data, target = _exported(raw_source, MutationId.M1)
    with pytest.raises(ImportRejected, match="not a run manifest"):
        accept_imported_manifest({"mutation": "M1"}, target, registry())
    manual = dict(data, verifier="gemino", verifier_version="2.11.0")
    with pytest.raises(ImportRejected, match="only automated"):
        accept_imported_manifest(manual, target, registry())


class _Fixed(ReferenceAdapter):
    """Stands in for an automated third-party adapter in the service registry."""

    key = "aff4-forensic"
    display_name = "aff4-forensic"
    version = "0.1.2"

    def run(
        self,
        container: bytes,
        profile: Profile,
        *,
        workdir: Path,
        sandbox_prefix: Sequence[str] = (),
    ) -> AdapterOutcome:
        raise AssertionError("an imported run must not execute the verifier")


def test_baseline_import_keeps_the_verdict(raw_source: bytes) -> None:
    data, target = _exported(raw_source, MutationId.M12)
    data["verifier"] = "aff4-forensic"
    data["verifier_name"] = "aff4-forensic"
    data["verifier_version"] = "0.1.2"
    accepted = accept_imported_manifest(data, target, {"aff4-forensic": _Fixed()})
    assert accepted.baseline_verdict is Verdict.VALID
    assert accepted.result is None
    assert accepted.verifier == "aff4-forensic"


def test_export_marks_imported_runs(raw_source: bytes) -> None:
    data, target = _exported(raw_source, MutationId.M1)
    accepted = accept_imported_manifest(data, target, registry())
    rows = to_csv([("run-1", accepted)]).splitlines()
    assert rows[1].split(",")[CSV_COLUMNS.index("imported")] == "true"
