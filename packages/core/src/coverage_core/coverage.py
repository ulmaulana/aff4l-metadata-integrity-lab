"""The coverage matrix (PRD F8): mutations by verifiers under one profile.

Coverage for a verifier is detected divided by supported, shown as a fraction,
never as a ranking. A verifier's runs count only when its baseline run (M12)
reported the unmutated container as valid.
"""

import datetime as dt
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from coverage_core.mutations import MutationId
from coverage_core.profile import Profile
from coverage_core.results import Result, Verdict


@dataclass(frozen=True, slots=True)
class RunCell:
    """The latest run for one (mutation, verifier, profile) of one source container."""

    mutation: MutationId
    verifier: str
    profile: Profile
    source_digest: str
    run_id: str | None
    result: Result | None
    baseline_verdict: Verdict | None
    manual: bool
    capability_confirmed: bool
    finished_at: dt.datetime | None
    imported: bool = False

    def to_dict(self) -> dict[str, object]:
        return {
            "imported": self.imported,
            "mutation": self.mutation.value,
            "verifier": self.verifier,
            "profile": self.profile.to_dict(),
            "source_digest": self.source_digest,
            "run_id": self.run_id,
            "result": self.result.value if self.result else None,
            "baseline_verdict": self.baseline_verdict.value if self.baseline_verdict else None,
            "manual": self.manual,
            "capability_confirmed": self.capability_confirmed,
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
        }


@dataclass(frozen=True, slots=True)
class ColumnSummary:
    verifier: str
    baseline_verdict: Verdict | None
    counts: bool
    detected: int
    missed: int
    errors: int
    not_supported: int

    @property
    def supported(self) -> int:
        return self.detected + self.missed + self.errors

    def to_dict(self) -> dict[str, object]:
        return {
            "verifier": self.verifier,
            "baseline_verdict": self.baseline_verdict.value if self.baseline_verdict else None,
            "counts": self.counts,
            "detected": self.detected,
            "missed": self.missed,
            "errors": self.errors,
            "not_supported": self.not_supported,
            "supported": self.supported,
        }


@dataclass(frozen=True, slots=True)
class RowSummary:
    mutation: MutationId
    detected: int
    supported: int

    def to_dict(self) -> dict[str, object]:
        return {
            "mutation": self.mutation.value,
            "detected": self.detected,
            "supported": self.supported,
        }


@dataclass(frozen=True, slots=True)
class Matrix:
    profile: Profile
    source_digest: str | None
    rows: tuple[MutationId, ...]
    columns: tuple[str, ...]
    cells: dict[tuple[MutationId, str], RunCell] = field(default_factory=dict)
    column_summaries: tuple[ColumnSummary, ...] = ()
    row_summaries: tuple[RowSummary, ...] = ()

    @property
    def detected_total(self) -> int:
        return sum(c.detected for c in self.column_summaries if c.counts)

    @property
    def supported_total(self) -> int:
        return sum(c.supported for c in self.column_summaries if c.counts)

    def to_dict(self) -> dict[str, object]:
        return {
            "profile": self.profile.to_dict(),
            "source_digest": self.source_digest,
            "rows": [row.value for row in self.rows],
            "columns": list(self.columns),
            "cells": [cell.to_dict() for cell in self.cells.values()],
            "column_summaries": [summary.to_dict() for summary in self.column_summaries],
            "row_summaries": [summary.to_dict() for summary in self.row_summaries],
            "detected_total": self.detected_total,
            "supported_total": self.supported_total,
        }


def latest_cells(cells: Iterable[RunCell]) -> dict[tuple[MutationId, str, str], RunCell]:
    """Keep the most recently finished run per (mutation, verifier, profile)."""
    chosen: dict[tuple[MutationId, str, str], RunCell] = {}
    for cell in cells:
        key = (cell.mutation, cell.verifier, cell.profile.key)
        current = chosen.get(key)
        if current is None or _later(cell, current):
            chosen[key] = cell
    return chosen


def _later(candidate: RunCell, current: RunCell) -> bool:
    if candidate.finished_at is None:
        return False
    return current.finished_at is None or candidate.finished_at > current.finished_at


class MixedSourcesError(ValueError):
    """Runs of one profile come from more than one source container."""


def build_matrix(cells: Iterable[RunCell], verifiers: Sequence[str], profile: Profile) -> Matrix:
    """The matrix of one profile. All its runs must come from one source container,
    otherwise the baseline would gate runs it did not measure."""
    rows = tuple(MutationId)
    in_profile = [c for c in cells if c.profile.key == profile.key and c.verifier in verifiers]
    sources = {c.source_digest for c in in_profile}
    if len(sources) > 1:
        raise MixedSourcesError(
            f"runs for the {profile.key} profile come from {len(sources)} source containers"
        )
    chosen = {
        (mutation, verifier): cell
        for (mutation, verifier, _), cell in latest_cells(in_profile).items()
    }
    columns: list[ColumnSummary] = []
    for verifier in verifiers:
        baseline_cell = chosen.get((MutationId.M12, verifier))
        baseline = baseline_cell.baseline_verdict if baseline_cell else None
        results = [
            chosen[(mutation, verifier)].result
            for mutation in rows
            if mutation is not MutationId.M12 and (mutation, verifier) in chosen
        ]
        columns.append(
            ColumnSummary(
                verifier=verifier,
                baseline_verdict=baseline,
                counts=baseline is Verdict.VALID,
                detected=results.count(Result.DETECTED),
                missed=results.count(Result.MISSED),
                errors=results.count(Result.ERROR),
                not_supported=results.count(Result.NOT_SUPPORTED),
            )
        )
    counted = {column.verifier for column in columns if column.counts}
    row_summaries = []
    for mutation in rows:
        if mutation is MutationId.M12:
            continue
        row_results = [
            chosen[(mutation, v)].result
            for v in verifiers
            if v in counted and (mutation, v) in chosen
        ]
        row_summaries.append(
            RowSummary(
                mutation,
                detected=row_results.count(Result.DETECTED),
                supported=sum(1 for r in row_results if r is not Result.NOT_SUPPORTED),
            )
        )
    return Matrix(
        profile=profile,
        source_digest=next(iter(sources), None),
        rows=rows,
        columns=tuple(verifiers),
        cells=chosen,
        column_summaries=tuple(columns),
        row_summaries=tuple(row_summaries),
    )
