"""Run set export as CSV and JSON (PRD F10)."""

import csv
import io
import json
from collections.abc import Iterable, Mapping
from typing import Any

from coverage_core.runs import RunManifest
from coverage_core.spec import SPEC_REVISION

CSV_COLUMNS = (
    "run_id",
    "mutation",
    "verifier",
    "verifier_version",
    "mode",
    "manual",
    "imported",
    "hash_algorithm",
    "signature_form",
    "result",
    "baseline_verdict",
    "verdict",
    "support",
    "capability_confirmed",
    "sandboxed",
    "source_digest",
    "container_digest",
    "recipe_digest",
    "exit_code",
    "duration_ms",
    "openssl_version",
    "spec_revision",
    "started_at",
    "finished_at",
)

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _cell(value: object) -> str:
    text = "" if value is None else str(value)
    if text.startswith(_FORMULA_PREFIXES):
        return "'" + text
    return text


def csv_cell(value: object) -> str:
    """One CSV field, with spreadsheet formula prefixes neutralized."""
    return _cell(value)


def _row(run_id: str, manifest: RunManifest) -> list[str]:
    values: Mapping[str, object] = {
        "run_id": run_id,
        "mutation": manifest.mutation.value,
        "verifier": manifest.verifier,
        "verifier_version": manifest.verifier_version,
        "mode": manifest.mode.value,
        "manual": str(manifest.manual).lower(),
        "imported": str(manifest.imported).lower(),
        "hash_algorithm": manifest.profile.hash_algorithm.value,
        "signature_form": manifest.profile.signature_form.value,
        "result": manifest.result.value if manifest.result else "",
        "baseline_verdict": manifest.baseline_verdict.value if manifest.baseline_verdict else "",
        "verdict": manifest.verdict.value,
        "support": manifest.support.value if manifest.support else "",
        "capability_confirmed": str(manifest.capability_confirmed).lower(),
        "sandboxed": str(manifest.sandboxed).lower(),
        "source_digest": manifest.source_digest,
        "container_digest": manifest.container_digest,
        "recipe_digest": manifest.recipe_digest,
        "exit_code": manifest.exit_code,
        "duration_ms": manifest.duration_ms,
        "openssl_version": manifest.openssl_version,
        "spec_revision": manifest.spec_revision,
        "started_at": manifest.started_at.isoformat(),
        "finished_at": manifest.finished_at.isoformat(),
    }
    return [_cell(values[column]) for column in CSV_COLUMNS]


def to_csv(runs: Iterable[tuple[str, RunManifest]]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(CSV_COLUMNS)
    for run_id, manifest in runs:
        writer.writerow(_row(run_id, manifest))
    return buffer.getvalue()


def to_json(run_set: Mapping[str, Any], runs: Iterable[tuple[str, RunManifest]]) -> str:
    document = {
        "spec_revision": SPEC_REVISION,
        "run_set": dict(run_set),
        "runs": [{"run_id": run_id, "manifest": m.to_dict()} for run_id, m in runs],
    }
    return json.dumps(document, indent=2, ensure_ascii=False, sort_keys=False)
