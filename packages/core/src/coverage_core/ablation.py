"""Ablation study (research output R5, docs/research gap.md section 6).

One protection at a time is removed from the reference container and the whole
mutation catalog is run again. A mutation that targets an element the
configuration does not contain is not applicable: it is not run, it is listed
as "n/a" and it is left out of every fraction (docs/adr/0009-ablation-and-repeatability.md).
The tables are computed from stored runs only.
"""

import datetime as dt
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from coverage_core.adapters.base import VerifierAdapter
from coverage_core.builder import (
    SAMPLE_TIMESTAMP,
    BuildOptions,
    EvidenceFile,
    SignatureOptions,
    build_container,
    sample_files,
)
from coverage_core.digests import container_digest
from coverage_core.errors import MutationNotApplicable
from coverage_core.mutations import MutationId, MutationRequest, Recipe, apply, prepare
from coverage_core.pki import KeyType
from coverage_core.profile import Profile
from coverage_core.results import Result, Verdict
from coverage_core.runs import RunManifest, execute_run
from coverage_core.spec import HashAlgorithm, SignatureForm
from coverage_core.tables import ExportMeta, csv_text, make_meta, markdown_table, outcome_of

PURPOSE = "ablation"
NOT_APPLICABLE = "n/a"
ALL_ALGORITHMS = (HashAlgorithm.SHA256, HashAlgorithm.SHA512)


class AblationId(StrEnum):
    A0 = "A0"
    A1 = "A1"
    A2 = "A2"
    A3 = "A3"
    A4 = "A4"
    A5 = "A5"
    A6 = "A6"


@dataclass(frozen=True, slots=True)
class AblationConfig:
    """What a configuration keeps. `hash_file` empty means no information.turtle.hashes."""

    id: AblationId
    title: str
    hash_file: tuple[HashAlgorithm, ...]
    signed: bool
    secondary: bool

    @property
    def stream_algorithms(self) -> tuple[HashAlgorithm, ...]:
        """Digests of evidence members and the secondary store stay recorded in every
        configuration; ablation removes protections of the metadata, not the file digests."""
        return self.hash_file or ALL_ALGORITHMS

    def build_options(
        self,
        form: SignatureForm,
        *,
        seed: str | None,
        files: tuple[EvidenceFile, ...] | None = None,
        created: dt.datetime = SAMPLE_TIMESTAMP,
        key_type: KeyType = KeyType.RSA_2048,
    ) -> BuildOptions:
        return BuildOptions(
            files=files or sample_files(),
            container_name=f"{self.id.value}-{form.value}.aff4l",
            secondary=self.secondary,
            hash_algorithms=self.stream_algorithms,
            hash_file=bool(self.hash_file),
            signature=SignatureOptions(form, key_type=key_type) if self.signed else None,
            created=created,
            seed=seed,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id.value,
            "title": self.title,
            "hash_file": [a.value for a in self.hash_file],
            "signed": self.signed,
            "secondary": self.secondary,
        }


CONFIGS: Mapping[AblationId, AblationConfig] = {
    c.id: c
    for c in (
        AblationConfig(AblationId.A0, "Full", ALL_ALGORITHMS, True, True),
        AblationConfig(AblationId.A1, "No signature", ALL_ALGORITHMS, False, True),
        AblationConfig(AblationId.A2, "No hash file", (), True, True),
        AblationConfig(AblationId.A3, "SHA-256 only", (HashAlgorithm.SHA256,), True, True),
        AblationConfig(AblationId.A4, "SHA-512 only", (HashAlgorithm.SHA512,), True, True),
        AblationConfig(AblationId.A5, "No secondary store", ALL_ALGORITHMS, True, False),
        AblationConfig(AblationId.A6, "No protection", (), False, False),
    )
}


@dataclass(frozen=True, slots=True)
class AblationContainer:
    """One built container of a configuration, for one profile signature form.

    Unsigned configurations are built for each form too: the form is the view
    a run is classified under (Profile), and the bytes are the same.
    """

    config: AblationConfig
    form: SignatureForm
    seed: str
    data: bytes
    volume_arn: str

    @property
    def name(self) -> str:
        return f"{self.config.id.value}-{self.form.value}"

    @property
    def digest(self) -> str:
        return container_digest(self.data)

    def record(self) -> dict[str, Any]:
        return {
            **self.config.to_dict(),
            "signature": self.form.value if self.config.signed else None,
            "profile_signature_form": self.form.value,
            "seed": self.seed,
            "source_digest": self.digest,
        }


def build_containers(
    configs: Sequence[AblationId],
    forms: Sequence[SignatureForm],
    *,
    seed: str,
    files: tuple[EvidenceFile, ...] | None = None,
    created: dt.datetime = SAMPLE_TIMESTAMP,
    key_type: KeyType = KeyType.RSA_2048,
) -> list[AblationContainer]:
    """Build every configuration for every signature form. The seed fixes the
    resource names; only the generated test key makes signed bytes differ between builds."""
    built: list[AblationContainer] = []
    for config_id in dict.fromkeys(configs):
        config = CONFIGS[config_id]
        for form in dict.fromkeys(forms):
            item_seed = f"{seed}-{config.id.value}-{form.value}"
            result = build_container(
                config.build_options(
                    form, seed=item_seed, files=files, created=created, key_type=key_type
                )
            )
            built.append(AblationContainer(config, form, item_seed, result.data, result.volume_arn))
    return built


@dataclass(frozen=True, slots=True)
class PlannedRun:
    """One mutation of one container under one profile: applicable (with its mutated
    bytes) or not applicable (with the reason the element is absent)."""

    container: AblationContainer
    profile: Profile
    mutation: MutationId
    recipe: Recipe | None = None
    mutated: bytes | None = None
    reason: str | None = None

    @property
    def stem(self) -> str:
        """File stem shared with `coverage-lab run --out-dir` / `--recipes`."""
        return f"{self.container.name}-{self.mutation.value}-{self.profile.hash_algorithm.value}"


def plan(
    containers: Iterable[AblationContainer],
    hashes: Sequence[HashAlgorithm] = ALL_ALGORITHMS,
    mutations: Sequence[MutationId] | None = None,
) -> list[PlannedRun]:
    """Prepare every mutation. The applicability rule is the mutation lab's own: a
    mutation whose element is absent raises MutationNotApplicable and is not run."""
    planned: list[PlannedRun] = []
    for container in containers:
        for algorithm in hashes:
            profile = Profile(algorithm, container.form)
            for mutation in mutations or list(MutationId):
                try:
                    recipe = prepare(MutationRequest(mutation, profile), container.data)
                    result = apply(recipe, container.data)
                except MutationNotApplicable as error:
                    planned.append(PlannedRun(container, profile, mutation, reason=str(error)))
                    continue
                planned.append(
                    PlannedRun(container, profile, mutation, recipe=recipe, mutated=result.data)
                )
    return planned


@dataclass(frozen=True, slots=True)
class AblationRecord:
    run_id: str
    configuration: Mapping[str, Any]
    manifest: RunManifest


@dataclass(frozen=True, slots=True)
class NotApplicableRecord:
    configuration: Mapping[str, Any]
    profile: Profile
    mutation: MutationId
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "configuration": dict(self.configuration),
            "profile": self.profile.to_dict(),
            "mutation": self.mutation.value,
            "reason": self.reason,
        }


def run_id_for(item: PlannedRun, verifier: str) -> str:
    return f"{item.stem}-{verifier}"


@dataclass(frozen=True, slots=True)
class AblationRunSet:
    records: tuple[AblationRecord, ...]
    not_applicable: tuple[NotApplicableRecord, ...]
    run_set: Mapping[str, Any] = field(default_factory=dict)

    def to_document(self) -> dict[str, Any]:
        configurations = {str(r.configuration["id"]): r.configuration for r in self.records} | {
            str(n.configuration["id"]): n.configuration for n in self.not_applicable
        }
        return {
            "kind": "ablation",
            "run_set": {**self.run_set, "purpose": PURPOSE},
            "configurations": [configurations[key] for key in sorted(configurations)],
            "runs": [
                {
                    "run_id": r.run_id,
                    "configuration": dict(r.configuration),
                    "manifest": r.manifest.to_dict(),
                }
                for r in self.records
            ],
            "not_applicable": [n.to_dict() for n in self.not_applicable],
        }


def execute(
    planned: Iterable[PlannedRun],
    adapters: Mapping[str, VerifierAdapter],
    run_set: Mapping[str, Any] | None = None,
) -> AblationRunSet:
    """Run every applicable mutation with every adapter; list the others as not applicable."""
    records: list[AblationRecord] = []
    skipped: list[NotApplicableRecord] = []
    for item in planned:
        if item.recipe is None or item.mutated is None:
            skipped.append(
                NotApplicableRecord(
                    item.container.record(), item.profile, item.mutation, item.reason or ""
                )
            )
            continue
        for key, adapter in adapters.items():
            manifest = execute_run(adapter, item.recipe, item.mutated, item.profile)
            records.append(AblationRecord(run_id_for(item, key), item.container.record(), manifest))
    return AblationRunSet(tuple(records), tuple(skipped), dict(run_set or {}))


# --- the table, computed from a stored document --------------------------------------------


@dataclass(frozen=True, slots=True)
class AblationCell:
    configuration: Mapping[str, Any]
    signature_form: SignatureForm
    hash_algorithm: HashAlgorithm
    verifier: str
    mutation: MutationId
    status: str  # "result", "baseline" or "not_applicable"
    outcome: str  # a result, a baseline verdict or "n/a"
    run_id: str | None
    reason: str | None

    @property
    def config_id(self) -> str:
        return str(self.configuration["id"])

    @property
    def label(self) -> str:
        if self.status == "result":
            return Result(self.outcome).label
        if self.status == "baseline":
            return Verdict(self.outcome).value.capitalize()
        return NOT_APPLICABLE


@dataclass(frozen=True, slots=True)
class AblationSummary:
    config_id: str
    signature_form: SignatureForm
    hash_algorithm: HashAlgorithm
    verifier: str
    baseline_verdict: Verdict | None
    detected: int
    missed: int
    errors: int
    not_supported: int
    not_applicable: int

    @property
    def counts(self) -> bool:
        return self.baseline_verdict is Verdict.VALID

    @property
    def supported(self) -> int:
        return self.detected + self.missed + self.errors

    @property
    def fraction(self) -> str:
        if not self.counts:
            baseline = self.baseline_verdict.value if self.baseline_verdict else "missing"
            return f"not counted (baseline {baseline})"
        return f"{self.detected} / {self.supported}"


@dataclass(frozen=True, slots=True)
class AblationTable:
    meta: ExportMeta
    configurations: tuple[Mapping[str, Any], ...]
    cells: tuple[AblationCell, ...]
    summaries: tuple[AblationSummary, ...]

    def _verifiers(self) -> list[str]:
        return list(dict.fromkeys(c.verifier for c in self.cells))

    def to_dict(self) -> dict[str, Any]:
        return {
            **self.meta.to_dict(),
            "configurations": [dict(c) for c in self.configurations],
            "cells": [
                {
                    "configuration": c.config_id,
                    "signature_form": c.signature_form.value,
                    "hash_algorithm": c.hash_algorithm.value,
                    "verifier": c.verifier,
                    "mutation": c.mutation.value,
                    "status": c.status,
                    "outcome": c.outcome,
                    "run_id": c.run_id,
                    "reason": c.reason,
                }
                for c in self.cells
            ],
            "summaries": [
                {
                    "configuration": s.config_id,
                    "signature_form": s.signature_form.value,
                    "hash_algorithm": s.hash_algorithm.value,
                    "verifier": s.verifier,
                    "baseline_verdict": s.baseline_verdict.value if s.baseline_verdict else None,
                    "counts": s.counts,
                    "detected": s.detected,
                    "missed": s.missed,
                    "errors": s.errors,
                    "not_supported": s.not_supported,
                    "not_applicable": s.not_applicable,
                    "supported": s.supported,
                }
                for s in self.summaries
            ],
        }

    def to_csv(self) -> str:
        columns = (
            "run_set_id",
            "configuration",
            "configuration_title",
            "hash_file",
            "built_signature",
            "secondary",
            "signature_form",
            "hash_algorithm",
            "verifier",
            "verifier_version",
            "mutation",
            "status",
            "result",
            "baseline_verdict",
            "baseline_counts",
            "run_id",
            "reason",
            "spec_revision",
            "exported_at",
        )
        counts = {
            (s.config_id, s.signature_form, s.hash_algorithm, s.verifier): s.counts
            for s in self.summaries
        }
        rows = []
        for c in self.cells:
            config = c.configuration
            rows.append(
                (
                    self.meta.run_set.get("id", ""),
                    c.config_id,
                    config["title"],
                    "+".join(config["hash_file"]) or "none",
                    config["signature"] or "none",
                    str(config["secondary"]).lower(),
                    c.signature_form.value,
                    c.hash_algorithm.value,
                    c.verifier,
                    self.meta.version_text(c.verifier),
                    c.mutation.value,
                    c.status,
                    c.outcome if c.status == "result" else "",
                    c.outcome if c.status == "baseline" else "",
                    str(
                        counts[(c.config_id, c.signature_form, c.hash_algorithm, c.verifier)]
                    ).lower(),
                    c.run_id or "",
                    c.reason or "",
                    self.meta.spec_revision,
                    self.meta.exported_at,
                )
            )
        return csv_text(columns, rows)

    def to_markdown(self) -> str:
        lines = ["# Ablation study (R5)", "", *self.meta.markdown_lines(), ""]
        lines += ["## Configurations", ""]
        lines += markdown_table(
            ("Id", "Configuration", "Hash file", "Signature", "Secondary store"),
            (
                (
                    c["id"],
                    c["title"],
                    " + ".join(a.upper().replace("SHA", "SHA-") for a in c["hash_file"]) or "none",
                    "yes" if c["signed"] else "no",
                    "yes" if c["secondary"] else "no",
                )
                for c in self.configurations
            ),
        )
        config_ids = [str(c["id"]) for c in self.configurations]
        lookup = {
            (c.config_id, c.signature_form, c.hash_algorithm, c.verifier, c.mutation): c
            for c in self.cells
        }
        summary_lookup = {
            (s.config_id, s.signature_form, s.hash_algorithm, s.verifier): s for s in self.summaries
        }
        groups = list(
            dict.fromkeys((c.verifier, c.hash_algorithm, c.signature_form) for c in self.cells)
        )
        for verifier, algorithm, form in groups:
            lines += [
                "",
                f"## {verifier}, {algorithm.label} profile, {form.label}",
                "",
            ]
            rows: list[Sequence[object]] = []
            for mutation in MutationId:
                row: list[object] = [
                    "M12 (baseline)" if mutation is MutationId.M12 else mutation.value
                ]
                for config_id in config_ids:
                    cell = lookup.get((config_id, form, algorithm, verifier, mutation))
                    row.append(cell.label if cell else "-")
                rows.append(row)
            footer: list[object] = ["Detected / supported"]
            for config_id in config_ids:
                summary = summary_lookup.get((config_id, form, algorithm, verifier))
                footer.append(summary.fraction if summary else "-")
            rows.append(footer)
            lines += markdown_table(("Mutation", *config_ids), rows)
        lines += [
            "",
            "n/a: the mutation targets an element the configuration does not contain. "
            "It was not run and is not counted. A verifier's fraction counts only when its "
            "baseline run (M12) reported the unmutated container as valid.",
            "",
        ]
        return "\n".join(lines)


def _document_runs(
    document: Mapping[str, Any],
) -> list[tuple[str, Mapping[str, Any], RunManifest]]:
    return [
        (str(item["run_id"]), dict(item["configuration"]), RunManifest.from_dict(item["manifest"]))
        for item in document["runs"]
    ]


def ablation_table(
    document: Mapping[str, Any], exported_at: dt.datetime | None = None
) -> AblationTable:
    """The R5 table of one stored ablation run set. Runs of another purpose are refused,
    so outputs of different purposes never mix."""
    run_set = document.get("run_set", {})
    if document.get("kind") != "ablation" or run_set.get("purpose") != PURPOSE:
        raise ValueError("not an ablation run set (purpose must be 'ablation')")
    runs = _document_runs(document)
    skipped = [
        NotApplicableRecord(
            dict(item["configuration"]),
            Profile.from_dict(item["profile"]),
            MutationId(item["mutation"]),
            str(item["reason"]),
        )
        for item in document.get("not_applicable", [])
    ]
    meta = make_meta(run_set, (m for _, _, m in runs), exported_at)
    chosen: dict[tuple[str, SignatureForm, HashAlgorithm, str, MutationId], AblationCell] = {}
    finished: dict[tuple[str, SignatureForm, HashAlgorithm, str, MutationId], dt.datetime] = {}
    for run_id, configuration, manifest in runs:
        key = (
            str(configuration["id"]),
            manifest.profile.signature_form,
            manifest.profile.hash_algorithm,
            manifest.verifier,
            manifest.mutation,
        )
        if key in finished and finished[key] >= manifest.finished_at:
            continue
        finished[key] = manifest.finished_at
        status = "baseline" if manifest.is_baseline else "result"
        outcome = outcome_of(manifest)
        chosen[key] = AblationCell(
            configuration, key[1], key[2], key[3], key[4], status, outcome, run_id, None
        )
    verifiers = list(dict.fromkeys(m.verifier for _, _, m in runs))
    for na in skipped:
        for verifier in verifiers:
            key = (
                str(na.configuration["id"]),
                na.profile.signature_form,
                na.profile.hash_algorithm,
                verifier,
                na.mutation,
            )
            chosen.setdefault(
                key,
                AblationCell(
                    na.configuration,
                    key[1],
                    key[2],
                    verifier,
                    na.mutation,
                    "not_applicable",
                    NOT_APPLICABLE,
                    None,
                    na.reason,
                ),
            )
    form_order = list(SignatureForm)
    algorithm_order = list(HashAlgorithm)
    cells = tuple(
        sorted(
            chosen.values(),
            key=lambda c: (
                verifiers.index(c.verifier),
                algorithm_order.index(c.hash_algorithm),
                form_order.index(c.signature_form),
                c.config_id,
                c.mutation.number,
            ),
        )
    )
    summaries = _summaries(cells)
    configs = {c.config_id: c.configuration for c in cells}
    return AblationTable(meta, tuple(configs[k] for k in sorted(configs)), cells, summaries)


def _summaries(cells: Iterable[AblationCell]) -> tuple[AblationSummary, ...]:
    grouped: dict[tuple[str, SignatureForm, HashAlgorithm, str], list[AblationCell]] = {}
    for cell in cells:
        grouped.setdefault(
            (cell.config_id, cell.signature_form, cell.hash_algorithm, cell.verifier), []
        ).append(cell)
    summaries = []
    for (config_id, form, algorithm, verifier), group in grouped.items():
        baseline = next((Verdict(c.outcome) for c in group if c.status == "baseline"), None)
        outcomes = [c.outcome for c in group if c.status == "result"]
        summaries.append(
            AblationSummary(
                config_id,
                form,
                algorithm,
                verifier,
                baseline,
                detected=outcomes.count(Result.DETECTED.value),
                missed=outcomes.count(Result.MISSED.value),
                errors=outcomes.count(Result.ERROR.value),
                not_supported=outcomes.count(Result.NOT_SUPPORTED.value),
                not_applicable=sum(1 for c in group if c.status == "not_applicable"),
            )
        )
    return tuple(summaries)
