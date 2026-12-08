import csv
import datetime as dt
import io
import json
from collections.abc import Sequence
from pathlib import Path

import pytest

from coverage_core.adapters import ManualAdapter, ReferenceAdapter, registry
from coverage_core.adapters.base import AdapterHealth, AdapterOutcome, truncate_output
from coverage_core.capability import AdapterMode
from coverage_core.coverage import MixedSourcesError, RunCell, build_matrix, latest_cells
from coverage_core.export import CSV_COLUMNS, to_csv, to_json
from coverage_core.limits import MAX_CAPTURED_OUTPUT
from coverage_core.mutations import MutationId, MutationRequest, mutate
from coverage_core.profile import ALL_PROFILES, Profile
from coverage_core.results import Result, Support, Verdict
from coverage_core.runs import RunManifest, execute_run, record_manual_run
from coverage_core.spec import SPEC_REVISION, HashAlgorithm, SignatureForm

PROFILE = Profile(HashAlgorithm.SHA256, SignatureForm.RAW)
SHA512 = Profile(HashAlgorithm.SHA512, SignatureForm.RAW)


def _run(source: bytes, mutation: MutationId, profile: Profile = PROFILE) -> RunManifest:
    result = mutate(MutationRequest(mutation, profile), source)
    return execute_run(ReferenceAdapter(), result.recipe, result.data, profile)


def test_baseline_records_a_verdict_not_a_result(raw_source: bytes) -> None:
    manifest = _run(raw_source, MutationId.M12)
    assert manifest.is_baseline
    assert manifest.baseline_verdict is Verdict.VALID
    assert manifest.result is None
    assert manifest.support is None


def test_mutation_results_from_the_reference_verifier(raw_source: bytes) -> None:
    assert _run(raw_source, MutationId.M1).result is Result.DETECTED
    assert _run(raw_source, MutationId.M7).result is Result.MISSED
    assert _run(raw_source, MutationId.M10, PROFILE).result is Result.MISSED
    assert _run(raw_source, MutationId.M10, SHA512).result is Result.DETECTED


def test_manifest_contents_and_round_trip(raw_source: bytes) -> None:
    manifest = _run(raw_source, MutationId.M3)
    assert manifest.spec_revision == SPEC_REVISION
    assert manifest.verifier == "reference"
    assert manifest.mode is AdapterMode.AUTOMATED
    assert manifest.support is Support.SUPPORTED
    assert manifest.capability_confirmed
    assert not manifest.sandboxed
    assert manifest.exit_code == 0
    assert manifest.recipe["mutation"] == "M3"
    assert manifest.container_digest != manifest.source_digest
    assert json.loads(manifest.output)["valid"] is False
    again = RunManifest.from_dict(json.loads(json.dumps(manifest.to_dict())))
    assert again == manifest


class _Exploding(ReferenceAdapter):
    def run(
        self,
        container: bytes,
        profile: Profile,
        *,
        workdir: Path,
        sandbox_prefix: Sequence[str] = (),
    ) -> AdapterOutcome:
        raise RuntimeError("verifier crashed")


def test_adapter_failure_is_an_error_result(raw_source: bytes) -> None:
    result = mutate(MutationRequest(MutationId.M1, PROFILE), raw_source)
    manifest = execute_run(_Exploding(), result.recipe, result.data, PROFILE)
    assert manifest.verdict is Verdict.ERROR
    assert manifest.result is Result.ERROR
    assert manifest.error == "RuntimeError: verifier crashed"


class _Manual(ManualAdapter):
    key = "reference"
    display_name = "Manual stand-in"
    version = "1.0.0"


def test_manual_runs(raw_source: bytes) -> None:
    adapter = _Manual()
    assert adapter.health().ok
    result = mutate(MutationRequest(MutationId.M5, PROFILE), raw_source)
    with pytest.raises(ValueError):
        execute_run(adapter, result.recipe, result.data, PROFILE)
    with pytest.raises(NotImplementedError):
        adapter.run(result.data, PROFILE, workdir=Path())
    manifest = record_manual_run(
        adapter,
        result.recipe,
        result.digest,
        PROFILE,
        verdict=Verdict.INVALID,
        tool_version="1.0.0 (About dialog)",
        note="hash mismatch shown",
        evidence_sha256="ab" * 32,
        started_at=dt.datetime.now(dt.UTC),
    )
    assert manifest.manual
    assert manifest.result is Result.DETECTED
    assert manifest.details["tool_version"] == "1.0.0 (About dialog)"


def test_outcome_serialization_and_truncation() -> None:
    outcome = AdapterOutcome.failure("timed out after 60 s", duration_ms=60_000)
    assert AdapterOutcome.from_dict(outcome.to_dict()) == outcome
    text, truncated = truncate_output("é" * MAX_CAPTURED_OUTPUT)
    assert truncated
    assert len(text.encode()) <= MAX_CAPTURED_OUTPUT
    assert truncate_output("short") == ("short", False)


def test_registry_and_health() -> None:
    adapters = registry()
    assert list(adapters) == [
        "reference",
        "factum-rs",
        "aff4-forensic",
        "gemino",
        "factum-rs-library",
        "gemino-library",
    ]
    health = adapters["reference"].health()
    assert isinstance(health, AdapterHealth)
    assert adapters["reference"].capabilities.verifier == "reference"


def _cell(
    mutation: MutationId,
    verifier: str,
    result: Result | None,
    baseline: Verdict | None = None,
    at: int = 0,
    source: str = "source-a",
) -> RunCell:
    return RunCell(
        mutation=mutation,
        verifier=verifier,
        profile=PROFILE,
        source_digest=source,
        run_id=f"{mutation.value}-{verifier}-{at}",
        result=result,
        baseline_verdict=baseline,
        manual=False,
        capability_confirmed=True,
        finished_at=dt.datetime(2026, 11, 27, tzinfo=dt.UTC) + dt.timedelta(minutes=at),
    )


def test_matrix_fractions_and_baseline_gate() -> None:
    cells = [
        _cell(MutationId.M12, "a", None, Verdict.VALID),
        _cell(MutationId.M1, "a", Result.DETECTED),
        _cell(MutationId.M2, "a", Result.MISSED),
        _cell(MutationId.M3, "a", Result.NOT_SUPPORTED),
        _cell(MutationId.M4, "a", Result.ERROR),
        _cell(MutationId.M12, "b", None, Verdict.INVALID),
        _cell(MutationId.M1, "b", Result.DETECTED),
    ]
    matrix = build_matrix(cells, ["a", "b"], PROFILE)
    a, b = matrix.column_summaries
    assert (a.detected, a.supported, a.not_supported, a.counts) == (1, 3, 1, True)
    assert (b.detected, b.counts) == (1, False)
    assert matrix.detected_total == 1
    assert matrix.supported_total == 3
    m1 = next(r for r in matrix.row_summaries if r.mutation is MutationId.M1)
    assert (m1.detected, m1.supported) == (1, 1)
    assert len(matrix.rows) == 12
    assert matrix.to_dict()["supported_total"] == 3


def test_matrix_uses_the_latest_run_and_profile() -> None:
    old = _cell(MutationId.M1, "a", Result.MISSED, at=0)
    new = _cell(MutationId.M1, "a", Result.DETECTED, at=5)
    assert latest_cells([new, old])[(MutationId.M1, "a", PROFILE.key)] is new
    matrix = build_matrix([old, new], ["a"], SHA512)
    assert matrix.cells == {}
    assert build_matrix([old, new], ["a"], PROFILE).source_digest == "source-a"


def test_matrix_refuses_mixed_sources() -> None:
    cells = [
        _cell(MutationId.M1, "a", Result.DETECTED, source="one"),
        _cell(MutationId.M2, "a", Result.MISSED, source="two"),
    ]
    with pytest.raises(MixedSourcesError):
        build_matrix(cells, ["a"], PROFILE)
    assert len(ALL_PROFILES) == 4


def test_csv_and_json_export(raw_source: bytes) -> None:
    manifests = [
        ("run-1", _run(raw_source, MutationId.M1)),
        ("run-2", _run(raw_source, MutationId.M12)),
    ]
    rows = list(csv.reader(io.StringIO(to_csv(manifests))))
    assert tuple(rows[0]) == CSV_COLUMNS
    assert rows[1][CSV_COLUMNS.index("result")] == "detected"
    assert rows[2][CSV_COLUMNS.index("baseline_verdict")] == "valid"
    document = json.loads(to_json({"name": "demo"}, manifests))
    assert document["run_set"] == {"name": "demo"}
    assert document["runs"][0]["manifest"]["mutation"] == "M1"


def test_csv_neutralizes_formulas() -> None:
    from coverage_core.export import _cell as export_cell

    assert export_cell("=cmd()") == "'=cmd()"
    assert export_cell("-1") == "'-1"
    assert export_cell(None) == ""
    assert export_cell("abc") == "abc"
