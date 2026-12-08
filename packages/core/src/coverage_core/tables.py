"""Shared pieces of the generated research tables (R5, R6).

Every table export carries the specification revision, the verifier versions
and the export time (docs/research gap.md section 7). Tables are computed from
stored runs; nothing here is typed by hand.
"""

import csv
import datetime as dt
import io
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from coverage_core.export import csv_cell
from coverage_core.runs import RunManifest
from coverage_core.spec import SPEC_REVISION


@dataclass(frozen=True, slots=True)
class ExportMeta:
    spec_revision: str
    exported_at: str
    run_set: Mapping[str, Any]
    verifier_versions: Mapping[str, tuple[str, ...]]

    def to_dict(self) -> dict[str, Any]:
        return {
            "spec_revision": self.spec_revision,
            "exported_at": self.exported_at,
            "run_set": dict(self.run_set),
            "verifier_versions": {k: list(v) for k, v in self.verifier_versions.items()},
        }

    def version_text(self, verifier: str) -> str:
        return ", ".join(self.verifier_versions.get(verifier, ()))

    def markdown_lines(self) -> list[str]:
        versions = "; ".join(f"{key} {', '.join(v)}" for key, v in self.verifier_versions.items())
        return [
            f"- Specification: {self.spec_revision}",
            f"- Run set: {self.run_set.get('id', '(unnamed)')} ({self.run_set.get('purpose', '')})",
            f"- Verifier versions: {versions or '(none)'}",
            f"- Exported at: {self.exported_at}",
        ]


def make_meta(
    run_set: Mapping[str, Any],
    manifests: Iterable[RunManifest],
    exported_at: dt.datetime | None = None,
) -> ExportMeta:
    versions: dict[str, set[str]] = {}
    for manifest in manifests:
        versions.setdefault(manifest.verifier, set()).add(manifest.verifier_version)
    when = (exported_at or dt.datetime.now(dt.UTC)).astimezone(dt.UTC).replace(microsecond=0)
    return ExportMeta(
        spec_revision=SPEC_REVISION,
        exported_at=when.isoformat(),
        run_set=dict(run_set),
        verifier_versions={k: tuple(sorted(v)) for k, v in sorted(versions.items())},
    )


def outcome_of(manifest: RunManifest) -> str:
    """The recorded outcome of a run: the baseline verdict for M12, else the result."""
    recorded = manifest.baseline_verdict if manifest.is_baseline else manifest.result
    if recorded is None:
        raise ValueError(f"run of {manifest.mutation.value} records no result")
    return recorded.value


def csv_text(columns: Sequence[str], rows: Iterable[Sequence[object]]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(columns)
    for row in rows:
        writer.writerow([csv_cell(value) for value in row])
    return buffer.getvalue()


def markdown_table(headers: Sequence[str], rows: Iterable[Sequence[object]]) -> list[str]:
    def escape(value: object) -> str:
        return str(value).replace("|", "\\|").replace("\n", " ")

    lines = ["| " + " | ".join(escape(h) for h in headers) + " |"]
    lines.append("| " + " | ".join("---" for _ in headers) + " |")
    lines += ["| " + " | ".join(escape(v) for v in row) + " |" for row in rows]
    return lines
