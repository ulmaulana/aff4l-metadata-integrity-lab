"""Import the results an examiner recorded by hand in a table (PRD F6, F13).

factum-rs and Gemino are graphical tools. The examiner opens each distinct
container once and writes down what the tool showed, one row per container
(`verifier, file, sha256, verdict_shown, message_shown, screenshot`). This
module turns those rows into run manifests with the same logic as the web
form: `record_manual_run` classifies the verdict against the capability
table, exactly as for a single manually recorded run. Nothing is inferred:
the shown text is stored verbatim next to the verdict, and a row that cannot
be read as Valid, Invalid or Error stops the import.

A row belongs to every planned run whose container has the same SHA-256, so
one observation fills all runs with identical bytes.
"""

import csv
import datetime as dt
import io
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from coverage_core.adapters.base import ManualAdapter, VerifierAdapter
from coverage_core.capability import AdapterMode
from coverage_core.errors import CoverageError
from coverage_core.mutations import MutationId, Recipe
from coverage_core.profile import Profile
from coverage_core.results import Verdict
from coverage_core.runs import RunManifest, record_manual_run

COLUMNS = ("verifier", "file", "sha256", "verdict_shown", "message_shown", "screenshot")

_SHA256 = re.compile(r"[0-9a-f]{64}")
_EXPLICIT = re.compile(r"=>\s*(valid|invalid|error)\s*$", re.IGNORECASE)

# What each tool shows, as documented in the adapter of that version
# (adapters/factum.py, adapters/gemino.py). Compared on the start of the text,
# case-insensitively.
_SHOWN_PREFIXES: Mapping[str, tuple[tuple[str, Verdict], ...]] = {
    "factum-rs": (
        ("\u2717", Verdict.INVALID),  # cross mark: overall FAIL
        ("\u2713", Verdict.VALID),  # check mark: overall OK
        ("\u26a0", Verdict.VALID),  # warning sign only: overall WARN
        ("verification failed", Verdict.ERROR),
    ),
    "gemino": (
        ("hash verification error", Verdict.INVALID),
        ("done", Verdict.VALID),
        ("unable to verify", Verdict.ERROR),
    ),
}


class ManualImportError(CoverageError):
    """The recorded table cannot be imported as it is."""


@dataclass(frozen=True, slots=True)
class Observation:
    """One row of the table: what a tool showed for one container."""

    verifier: str  # adapter key
    file: str
    sha256: str
    verdict_shown: str
    message_shown: str
    screenshot: str
    row: int  # line number in the table, for messages


@dataclass(frozen=True, slots=True)
class PlannedContainer:
    """One planned run's container: replayed from its recipe, byte for byte."""

    stem: str
    source_name: str
    recipe: Recipe
    digest: str
    profile: Profile


@dataclass(frozen=True, slots=True)
class ImportOutcome:
    manifests: tuple[tuple[str, RunManifest], ...]
    not_run: tuple[tuple[str, str], ...]  # run id, reason
    unused: tuple[Observation, ...]  # rows that matched no planned run


def resolve_verifier(name: str, adapters: Mapping[str, VerifierAdapter]) -> str:
    """The manual adapter key named by a table cell: its key or its first word."""
    candidates = [
        key
        for key, adapter in adapters.items()
        if adapter.mode is AdapterMode.MANUAL and name in (key, key.split("-")[0])
    ]
    if len(candidates) != 1:
        raise ManualImportError(f"{name!r} is not a manual verifier")
    return candidates[0]


def read_observations(text: str, adapters: Mapping[str, VerifierAdapter]) -> list[Observation]:
    """Parse the table. Blank rows (an unfilled template line) are an error, not skipped."""
    reader = csv.DictReader(io.StringIO(text))
    if tuple(reader.fieldnames or ()) != COLUMNS:
        raise ManualImportError(f"the table needs exactly the columns {', '.join(COLUMNS)}")
    rows: list[Observation] = []
    for row in reader:
        number = reader.line_num
        cells = {k: (row.get(k) or "").strip() for k in COLUMNS}
        where = f"row {number}"
        try:
            key = resolve_verifier(cells["verifier"], adapters)
        except ManualImportError as error:
            raise ManualImportError(f"{where}: {error}") from error
        sha = cells["sha256"].lower()
        if not _SHA256.fullmatch(sha):
            raise ManualImportError(f"{where}: sha256 is not 64 hex digits")
        if not cells["verdict_shown"]:
            raise ManualImportError(f"{where} ({cells['file']}): verdict_shown is empty")
        if not cells["screenshot"]:
            raise ManualImportError(f"{where} ({cells['file']}): screenshot is empty")
        rows.append(
            Observation(
                key,
                cells["file"],
                sha,
                cells["verdict_shown"],
                cells["message_shown"],
                cells["screenshot"],
                number,
            )
        )
    return rows


def shown_verdict(observation: Observation) -> Verdict:
    """The lab verdict for a row: Valid, Invalid or Error, or an error if it is not clear.

    Order of authority: the examiner's explicit `=> Valid|Invalid|Error` at the end of
    message_shown; then the tool's own text in verdict_shown, by the adapter's documented
    rule; the words valid, invalid and error are accepted for any tool. If the explicit
    verdict and the shown text disagree, the row is refused.
    """
    where = f"row {observation.row} ({observation.file})"
    shown = observation.verdict_shown.strip().casefold()
    from_text: Verdict | None = None
    markers = _SHOWN_PREFIXES.get(observation.verifier, ())
    if shown in {v.value for v in Verdict}:
        from_text = Verdict(shown)
    else:
        for prefix, verdict in markers:
            if shown.startswith(prefix):
                from_text = verdict
                break
    match = _EXPLICIT.search(observation.message_shown)
    explicit = Verdict(match.group(1).lower()) if match else None
    if from_text is not None and any(
        marker in shown and verdict is not from_text for marker, verdict in markers
    ):
        # The text also carries another verdict's marker: never pick one of them.
        if explicit is None:
            raise ManualImportError(
                f"{where}: {observation.verdict_shown!r} shows markers of more than one "
                "verdict; end message_shown with '=> Valid', '=> Invalid' or '=> Error'"
            )
        from_text = None
    if explicit is not None and from_text is not None and explicit is not from_text:
        raise ManualImportError(
            f"{where}: the shown text means {from_text.value} but the note says "
            f"=> {explicit.value}; fix the row"
        )
    chosen = explicit or from_text
    if chosen is None:
        raise ManualImportError(
            f"{where}: cannot read {observation.verdict_shown!r} as a verdict; "
            "end message_shown with '=> Valid', '=> Invalid' or '=> Error'"
        )
    return chosen


def _by_digest(observations: Iterable[Observation]) -> dict[tuple[str, str], Observation]:
    found: dict[tuple[str, str], Observation] = {}
    for observation in observations:
        key = (observation.verifier, observation.sha256)
        earlier = found.get(key)
        if earlier is None:
            found[key] = observation
        elif (
            shown_verdict(earlier) is not shown_verdict(observation)
            or earlier.screenshot != observation.screenshot
        ):
            raise ManualImportError(
                f"rows {earlier.row} and {observation.row} give different observations "
                f"for the same {observation.verifier} container {observation.sha256[:12]}"
            )
    return found


def import_manual_runs(
    planned: Sequence[PlannedContainer],
    observations: Sequence[Observation],
    adapters: Mapping[str, VerifierAdapter],
    *,
    tool_versions: Mapping[str, str],
    screenshot_sha256: Callable[[str], str],
    table_name: str,
    now: dt.datetime | None = None,
) -> ImportOutcome:
    """Manifests for every planned run of every verifier in the table.

    Every run needs a row, except the other runs of a verifier whose baseline (M12) for
    that source and profile is not Valid: those are not counted (ADR 0002), so they are
    reported as not run when they have no row, and recorded when they have one. A missing
    baseline row, or any other missing row, stops the import before any manifest is made.
    """
    now = now or dt.datetime.now(dt.UTC)
    table = _by_digest(observations)
    verifiers = sorted({o.verifier for o in observations})
    for key in verifiers:
        shown = tool_versions.get(key, "").strip()
        if not shown:
            raise ManualImportError(f"give the tool version shown for {key}")
        if adapters[key].version not in shown:
            raise ManualImportError(
                f"{key}: the tool version shown ({shown!r}) is not {adapters[key].version}, "
                "the version this lab's capability table describes"
            )
    used: set[tuple[str, str]] = set()
    manifests: dict[tuple[str, str], RunManifest] = {}
    baseline_ok: dict[tuple[str, str, str], bool] = {}
    missing: list[str] = []
    not_run: list[tuple[str, str]] = []
    order = sorted(planned, key=lambda p: p.recipe.mutation is not MutationId.M12)
    for container in order:
        for key in verifiers:
            adapter = adapters[key]
            if not isinstance(adapter, ManualAdapter):
                raise ManualImportError(f"{key} is not a manual verifier")
            run_id = f"{container.stem}-{key}"
            gate = (key, container.recipe.source_digest, container.profile.hash_algorithm.value)
            observation = table.get((key, container.digest))
            is_baseline = container.recipe.mutation is MutationId.M12
            if observation is None:
                if is_baseline:
                    missing.append(f"{run_id}: no row for {container.digest[:12]} (baseline)")
                elif baseline_ok.get(gate) is False:
                    not_run.append((run_id, "baseline is not Valid, so the run is not counted"))
                else:
                    missing.append(f"{run_id}: no row for {container.digest[:12]}")
                continue
            used.add((key, container.digest))
            sha = screenshot_sha256(observation.screenshot)
            manifest = record_manual_run(
                adapter,
                container.recipe,
                container.digest,
                container.profile,
                verdict=shown_verdict(observation),
                tool_version=tool_versions[key].strip(),
                note=observation.message_shown,
                evidence_sha256=sha,
                started_at=now,
            )
            details: dict[str, Any] = {
                **manifest.details,
                "recorded_by": "person",
                "imported_from_table": table_name,
                "table_row": observation.row,
                "verdict_shown": observation.verdict_shown,
                "screenshot_file": observation.screenshot,
            }
            manifest = replace(manifest, details=details)
            manifests[(container.stem, key)] = manifest
            if is_baseline:
                baseline_ok[gate] = manifest.baseline_verdict is Verdict.VALID
    if missing:
        listed = "\n  ".join(missing[:20])
        more = f"\n  ... and {len(missing) - 20} more" if len(missing) > 20 else ""
        raise ManualImportError(f"{len(missing)} runs have no row in the table:\n  {listed}{more}")
    unused = tuple(o for o in observations if (o.verifier, o.sha256) not in used)
    ordered = [
        (f"{c.stem}-{key}", manifests[(c.stem, key)])
        for c in planned
        for key in verifiers
        if (c.stem, key) in manifests
    ]
    return ImportOutcome(tuple(ordered), tuple(not_run), unused)
