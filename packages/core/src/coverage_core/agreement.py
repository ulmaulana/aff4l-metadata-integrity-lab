"""Repeatability (research output R6, docs/research gap.md section 5).

The same plan is run several times on the same stored containers. A cell agrees
when every repeat recorded the same result (the baseline verdict for M12). A
cell missing from a repeat counts as a disagreement; it is never filled in.
The table is computed from the stored run exports.
"""

import datetime as dt
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from coverage_core.mutations import MutationId
from coverage_core.profile import Profile
from coverage_core.runs import RunManifest
from coverage_core.tables import ExportMeta, csv_text, make_meta, markdown_table, outcome_of

PURPOSE = "repeatability"

type _Key = tuple[str, MutationId, str, str, str]


@dataclass(frozen=True, slots=True)
class AgreementCell:
    configuration: str
    mutation: MutationId
    verifier: str
    profile: Profile
    source_digest: str
    outcomes: tuple[str, ...]  # per repeat; "" when the repeat has no such run
    verdicts: tuple[str, ...]
    run_ids: tuple[str | None, ...]
    container_digests: tuple[str, ...]

    @property
    def complete(self) -> bool:
        return all(self.outcomes)

    @property
    def agree(self) -> bool:
        return self.complete and len(set(self.outcomes)) == 1

    @property
    def verdict_agree(self) -> bool:
        return self.complete and len(set(self.verdicts)) == 1

    @property
    def container_agree(self) -> bool:
        return self.complete and len(set(self.container_digests)) == 1


@dataclass(frozen=True, slots=True)
class AgreementSummary:
    verifier: str
    cells: int
    agreeing: int
    incomplete: int

    @property
    def disagreeing(self) -> int:
        return self.cells - self.agreeing

    @property
    def fraction(self) -> str:
        return f"{self.agreeing} / {self.cells}"


@dataclass(frozen=True, slots=True)
class AgreementTable:
    meta: ExportMeta
    repeats: int
    cells: tuple[AgreementCell, ...]
    summaries: tuple[AgreementSummary, ...]

    @property
    def disagreements(self) -> tuple[AgreementCell, ...]:
        return tuple(c for c in self.cells if not c.agree)

    def to_dict(self) -> dict[str, Any]:
        return {
            **self.meta.to_dict(),
            "repeats": self.repeats,
            "summaries": [
                {
                    "verifier": s.verifier,
                    "cells": s.cells,
                    "agreeing": s.agreeing,
                    "disagreeing": s.disagreeing,
                    "incomplete": s.incomplete,
                }
                for s in self.summaries
            ],
            "cells": [_cell_dict(c) for c in self.cells],
            "disagreements": [_cell_dict(c) for c in self.disagreements],
        }

    def to_csv(self) -> str:
        columns = [
            "run_set_id",
            "configuration",
            "mutation",
            "verifier",
            "verifier_version",
            "hash_algorithm",
            "signature_form",
            "source_digest",
            "agree",
            "verdict_agree",
            "container_agree",
        ]
        for index in range(1, self.repeats + 1):
            columns += [f"result_{index}", f"run_id_{index}"]
        columns += ["spec_revision", "exported_at"]
        rows = []
        for c in self.cells:
            row: list[object] = [
                self.meta.run_set.get("id", ""),
                c.configuration,
                c.mutation.value,
                c.verifier,
                self.meta.version_text(c.verifier),
                c.profile.hash_algorithm.value,
                c.profile.signature_form.value,
                c.source_digest,
                str(c.agree).lower(),
                str(c.verdict_agree).lower(),
                str(c.container_agree).lower(),
            ]
            for outcome, run_id in zip(c.outcomes, c.run_ids, strict=True):
                row += [outcome, run_id or ""]
            rows.append([*row, self.meta.spec_revision, self.meta.exported_at])
        return csv_text(columns, rows)

    def to_markdown(self) -> str:
        lines = [
            "# Repeatability (R6)",
            "",
            *self.meta.markdown_lines(),
            f"- Repeats: {self.repeats}",
            "",
            "## Agreement per verifier",
            "",
            *markdown_table(
                ("Verifier", "Cells", "Agreeing", "Disagreeing", "Incomplete"),
                (
                    (s.verifier, s.cells, s.fraction, s.disagreeing, s.incomplete)
                    for s in self.summaries
                ),
            ),
            "",
            "## Disagreements",
            "",
        ]
        if not self.disagreements:
            lines.append("None: every cell has the same result in every repeat.")
        else:
            headers = ["Configuration", "Mutation", "Verifier", "Profile"]
            headers += [f"Result {i}" for i in range(1, self.repeats + 1)]
            headers += [f"Run id {i}" for i in range(1, self.repeats + 1)]
            lines += markdown_table(
                headers,
                (
                    [c.configuration or "-", c.mutation.value, c.verifier, c.profile.key]
                    + [o or "(missing)" for o in c.outcomes]
                    + [r or "(missing)" for r in c.run_ids]
                    for c in self.disagreements
                ),
            )
        lines.append("")
        return "\n".join(lines)


def _cell_dict(cell: AgreementCell) -> dict[str, Any]:
    return {
        "configuration": cell.configuration,
        "mutation": cell.mutation.value,
        "verifier": cell.verifier,
        "profile": cell.profile.to_dict(),
        "source_digest": cell.source_digest,
        "agree": cell.agree,
        "verdict_agree": cell.verdict_agree,
        "container_agree": cell.container_agree,
        "outcomes": list(cell.outcomes),
        "verdicts": list(cell.verdicts),
        "run_ids": list(cell.run_ids),
        "container_digests": list(cell.container_digests),
    }


def compute_agreement(
    documents: Sequence[Mapping[str, Any]], exported_at: dt.datetime | None = None
) -> AgreementTable:
    """Per-cell agreement of two or more run exports of the same plan.

    A cell is identified by configuration (ablation exports), mutation, verifier,
    profile and source container digest. Within one export the latest run of a
    cell is used.
    """
    if len(documents) < 2:
        raise ValueError("agreement needs at least two repeats")
    purposes = {str(d.get("run_set", {}).get("purpose", "")) for d in documents}
    if len(purposes) > 1:
        raise ValueError(f"the repeats have different purposes: {sorted(purposes)}")
    repeats: list[dict[_Key, tuple[str, RunManifest]]] = []
    manifests: list[RunManifest] = []
    for document in documents:
        found: dict[_Key, tuple[str, RunManifest]] = {}
        for item in document["runs"]:
            manifest = RunManifest.from_dict(item["manifest"])
            configuration = str(item.get("configuration", {}).get("id", ""))
            key = (
                configuration,
                manifest.mutation,
                manifest.verifier,
                manifest.profile.key,
                manifest.source_digest,
            )
            current = found.get(key)
            if current is None or manifest.finished_at > current[1].finished_at:
                found[key] = (str(item["run_id"]), manifest)
            manifests.append(manifest)
        repeats.append(found)
    keys = sorted(
        {key for found in repeats for key in found},
        key=lambda k: (k[2], k[0], k[3], k[1].number, k[4]),
    )
    cells = []
    for key in keys:
        present = [found.get(key) for found in repeats]
        reference = next(entry for entry in present if entry is not None)[1]
        cells.append(
            AgreementCell(
                configuration=key[0],
                mutation=key[1],
                verifier=key[2],
                profile=reference.profile,
                source_digest=key[4],
                outcomes=tuple(outcome_of(e[1]) if e else "" for e in present),
                verdicts=tuple(e[1].verdict.value if e else "" for e in present),
                run_ids=tuple(e[0] if e else None for e in present),
                container_digests=tuple(e[1].container_digest if e else "" for e in present),
            )
        )
    summaries = []
    for verifier in dict.fromkeys(c.verifier for c in cells):
        own = [c for c in cells if c.verifier == verifier]
        summaries.append(
            AgreementSummary(
                verifier,
                cells=len(own),
                agreeing=sum(1 for c in own if c.agree),
                incomplete=sum(1 for c in own if not c.complete),
            )
        )
    run_set = {
        **documents[0].get("run_set", {}),
        "purpose": PURPOSE,
        "source_purpose": next(iter(purposes)) or None,
    }
    return AgreementTable(
        make_meta(run_set, manifests, exported_at), len(documents), tuple(cells), tuple(summaries)
    )
