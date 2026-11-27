"""coverage-lab: build, inspect, verify, mutate and run from a terminal (PRD F13).

A thin layer over coverage_core. Output is text for people, or CSV / JSON for
the research write-up and CI.
"""

import datetime as dt
import json
from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer

from coverage_core import __version__
from coverage_core.adapters import registry
from coverage_core.builder import (
    BuildOptions,
    EvidenceFile,
    SignatureOptions,
    build_container,
    sample_files,
)
from coverage_core.capability import AdapterMode
from coverage_core.coverage import MixedSourcesError, RunCell, build_matrix
from coverage_core.diff import compare_members, hash_impact, member_diff
from coverage_core.digests import container_digest
from coverage_core.errors import CoverageError
from coverage_core.export import to_csv, to_json
from coverage_core.inspector import inspect
from coverage_core.mutations import (
    CATALOG,
    MutationId,
    MutationRequest,
    Recipe,
    apply,
    editable_fields,
    prepare,
)
from coverage_core.pki import KeyType, detect_form, load_signing_material
from coverage_core.plans import execute_plan_item, read_plan
from coverage_core.profile import Profile
from coverage_core.results import Verdict
from coverage_core.runs import RunManifest, execute_run
from coverage_core.spec import SIGNATURE_FILE, HashAlgorithm, SignatureForm
from coverage_core.verifier import VerificationPolicy, verify
from coverage_core.zipio import read_container

app = typer.Typer(
    name="coverage-lab",
    help="AFF4-L Coverage Lab command-line tool.",
    no_args_is_help=True,
    add_completion=False,
)


class Format(StrEnum):
    TEXT = "text"
    JSON = "json"


class ExportFormat(StrEnum):
    CSV = "csv"
    JSON = "json"


class SignatureChoice(StrEnum):
    NONE = "none"
    CMS = "cms"
    RAW = "raw"


def _fail(message: str, code: int = 2) -> typer.Exit:
    typer.echo(f"Error: {message}", err=True)
    return typer.Exit(code)


def _read(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError as error:
        raise _fail(f"cannot read {path}: {error.strerror}") from error


def _write(path: Path, data: bytes) -> None:
    try:
        path.write_bytes(data)
    except OSError as error:
        raise _fail(f"cannot write {path}: {error.strerror}") from error


def _emit(data: object) -> None:
    typer.echo(json.dumps(data, indent=2, ensure_ascii=False))


def _group(digest: str) -> str:
    return " ".join(digest[i : i + 4] for i in range(0, len(digest), 4))


@app.command()
def version() -> None:
    """Print the tool version."""
    typer.echo(f"coverage-lab {__version__}")


@app.command()
def build(
    output: Annotated[Path, typer.Argument(help="Container file to write.")],
    files: Annotated[
        list[Path] | None,
        typer.Option("--file", help="Evidence file; repeat. Default: the bundled samples."),
    ] = None,
    secondary: Annotated[bool, typer.Option(help="Write information.turtle.2.")] = True,
    hashes: Annotated[
        list[HashAlgorithm] | None, typer.Option("--hash", help="Digest algorithm; repeat.")
    ] = None,
    signature: Annotated[SignatureChoice, typer.Option(help="Signature form.")] = (
        SignatureChoice.CMS
    ),
    key_type: Annotated[KeyType, typer.Option(help="Key type of a generated chain.")] = (
        KeyType.RSA_2048
    ),
    chain: Annotated[Path | None, typer.Option(help="PEM certificate chain to sign with.")] = None,
    key: Annotated[Path | None, typer.Option(help="PEM private key for --chain.")] = None,
    seed: Annotated[str | None, typer.Option(help="Seed for resource names.")] = None,
    name: Annotated[str | None, typer.Option(help="Value of aff4:stored.")] = None,
    output_format: Annotated[Format, typer.Option("--format")] = Format.TEXT,
) -> None:
    """Build a reference container."""
    if (chain is None) != (key is None):
        raise _fail("--chain and --key go together")
    evidence = sample_files()
    if files:
        now = dt.datetime.now(dt.UTC)
        evidence = tuple(EvidenceFile(p.name, _read(p), "/" + p.name, now) for p in files)
    signature_options = None
    if signature is not SignatureChoice.NONE:
        material = None
        if chain is not None and key is not None:
            try:
                material = load_signing_material(_read(chain), _read(key))
            except CoverageError as error:
                raise _fail(str(error)) from error
        signature_options = SignatureOptions(
            SignatureForm(signature.value), material=material, key_type=key_type
        )
    try:
        result = build_container(
            BuildOptions(
                files=evidence,
                container_name=name or output.name,
                secondary=secondary,
                hash_algorithms=tuple(hashes or (HashAlgorithm.SHA256, HashAlgorithm.SHA512)),
                signature=signature_options,
                seed=seed,
            )
        )
    except (CoverageError, ValueError) as error:
        raise _fail(str(error)) from error
    _write(output, result.data)
    if output_format is Format.JSON:
        _emit({"path": str(output), **result.summary()})
        return
    typer.echo(f"Wrote {output} ({len(result.data)} bytes)")
    typer.echo(f"volume   {result.volume_arn}")
    typer.echo(f"digest   {_group(result.digest)}")


@app.command(name="inspect")
def inspect_command(
    container: Annotated[Path, typer.Argument(help="Container file.")],
    output_format: Annotated[Format, typer.Option("--format")] = Format.TEXT,
) -> None:
    """List members with their role and size, and the container digest."""
    data = _read(container)
    try:
        inspection = inspect(data, read_container(data))
    except CoverageError as error:
        raise _fail(str(error)) from error
    if output_format is Format.JSON:
        _emit(inspection.to_dict())
        return
    typer.echo(f"digest   {_group(inspection.digest)}")
    typer.echo(f"volume   {inspection.volume_arn or '(unknown)'}")
    for member in inspection.members:
        typer.echo(f"{member.role.value:<20} {member.size:>10}  {member.name}")


@app.command(name="verify")
def verify_command(
    container: Annotated[Path, typer.Argument(help="Container file.")],
    require: Annotated[
        list[HashAlgorithm] | None,
        typer.Option("--require-hash", help="Digest algorithm that must be recorded; repeat."),
    ] = None,
    require_signature: Annotated[bool, typer.Option(help="Treat unsigned as invalid.")] = False,
    output_format: Annotated[Format, typer.Option("--format")] = Format.TEXT,
) -> None:
    """Verify with the reference verifier. Exit code 0 when valid, 1 when invalid."""
    try:
        report = verify(
            read_container(_read(container)),
            VerificationPolicy(
                required_algorithms=frozenset(require or ()),
                require_signature=require_signature,
            ),
        )
    except CoverageError as error:
        raise _fail(str(error)) from error
    except Exception as error:  # exit code 1 means Invalid, so failures must not use it
        raise _fail(f"verification could not run: {type(error).__name__}: {error}") from error
    if output_format is Format.JSON:
        _emit(report.to_dict())
    else:
        for check in report.checks:
            algorithm = f" {check.algorithm}" if check.algorithm else ""
            typer.echo(
                f"{check.outcome.label:<10} {check.kind.value}{algorithm}  {check.member}"
                f"  {check.detail}"
            )
        typer.echo("Valid" if report.valid else "Invalid")
    raise typer.Exit(0 if report.valid else 1)


@app.command()
def catalog(output_format: Annotated[Format, typer.Option("--format")] = Format.TEXT) -> None:
    """List the mutation catalog."""
    if output_format is Format.JSON:
        _emit([spec.to_dict() for spec in CATALOG.values()])
        return
    for spec in CATALOG.values():
        typer.echo(f"{spec.id.value:<4} {spec.title}  [{', '.join(spec.elements) or 'none'}]")


@app.command()
def fields(
    container: Annotated[Path, typer.Argument(help="Container file.")],
    member: Annotated[str, typer.Argument(help="Turtle member, e.g. information.turtle.")],
    output_format: Annotated[Format, typer.Option("--format")] = Format.TEXT,
) -> None:
    """List the literals of a Turtle member that value edits can target."""
    try:
        literals = editable_fields(read_container(_read(container)), member)
    except CoverageError as error:
        raise _fail(str(error)) from error
    if output_format is Format.JSON:
        _emit(
            [
                {
                    "index": f.index,
                    "line": f.line,
                    "subject": f.subject,
                    "predicate": f.predicate,
                    "value": f.value,
                    "datatype": f.datatype,
                }
                for f in literals
            ]
        )
        return
    for f in literals:
        typer.echo(f"{f.index:>4}  line {f.line:<5} {f.predicate}  {f.value!r}")


def _profile(source: bytes, hash_algorithm: HashAlgorithm, form: SignatureForm | None) -> Profile:
    """The run profile: the source's own signature form, or --signature-form when unsigned."""
    try:
        signature = read_container(source).data(SIGNATURE_FILE)
    except CoverageError as error:
        raise _fail(str(error)) from error
    detected = detect_form(signature) if signature is not None else None
    if detected is not None and form is not None and form is not detected:
        raise _fail(f"the source is signed in {detected.value} form, not {form.value}")
    chosen = detected or form
    if chosen is None:
        raise _fail("the source's signature form is unknown (unsigned?); pass --signature-form")
    return Profile(hash_algorithm, chosen)


@app.command()
def mutate(
    source: Annotated[Path, typer.Argument(help="Source container.")],
    output: Annotated[Path, typer.Argument(help="Mutated container to write.")],
    mutation: Annotated[MutationId, typer.Option(help="Mutation id, M1 to M12.")],
    hash_algorithm: Annotated[HashAlgorithm, typer.Option("--hash")] = HashAlgorithm.SHA256,
    member: Annotated[str | None, typer.Option(help="Target member.")] = None,
    field: Annotated[int | None, typer.Option(help="Field index (see `fields`).")] = None,
    value: Annotated[str | None, typer.Option(help="New value.")] = None,
    algorithm: Annotated[HashAlgorithm | None, typer.Option(help="Digest to edit (M5).")] = None,
    offset: Annotated[int | None, typer.Option(help="Byte offset (M11).")] = None,
    xor: Annotated[int | None, typer.Option(help="XOR mask 1-255 (M11).")] = None,
    recipe_out: Annotated[Path | None, typer.Option(help="Write the recipe JSON here.")] = None,
    signature_form: Annotated[
        SignatureForm | None, typer.Option(help="Profile form for an unsigned source.")
    ] = None,
) -> None:
    """Apply one mutation and write the mutated container."""
    data = _read(source)
    profile = _profile(data, hash_algorithm, signature_form)
    try:
        recipe = prepare(
            MutationRequest(
                mutation,
                profile,
                member=member,
                field_index=field,
                new_value=value,
                algorithm=algorithm,
                offset=offset,
                xor_mask=xor,
            ),
            data,
        )
        result = apply(recipe, data)
    except CoverageError as error:
        raise _fail(str(error)) from error
    _write(output, result.data)
    if recipe_out is not None:
        _write(recipe_out, recipe.to_json().encode("utf-8"))
    changed = ", ".join(result.changed_members) or "none"
    typer.echo(f"Wrote {output}; changed members: {changed}")


@app.command()
def replay(
    source: Annotated[Path, typer.Argument(help="Source container.")],
    recipe: Annotated[Path, typer.Argument(help="Recipe JSON.")],
    output: Annotated[Path, typer.Argument(help="Mutated container to write.")],
) -> None:
    """Apply a stored recipe; the output is byte-identical to the first application."""
    try:
        result = apply(Recipe.from_json(_read(recipe).decode("utf-8")), _read(source))
    except (CoverageError, UnicodeDecodeError) as error:
        raise _fail(str(error)) from error
    _write(output, result.data)
    typer.echo(f"Wrote {output}; digest {_group(result.digest)}")


@app.command()
def diff(
    source: Annotated[Path, typer.Argument(help="Source container.")],
    mutated: Annotated[Path, typer.Argument(help="Mutated container.")],
    member: Annotated[str | None, typer.Option(help="Show the line diff of this member.")] = None,
    output_format: Annotated[Format, typer.Option("--format")] = Format.TEXT,
) -> None:
    """Compare members and show the hash impact of a mutation."""
    try:
        before = read_container(_read(source))
        after = read_container(_read(mutated))
    except CoverageError as error:
        raise _fail(str(error)) from error
    changes = compare_members(before, after)
    impacts = hash_impact(after)
    lines = member_diff(before, after, member) if member else []
    if output_format is Format.JSON:
        _emit(
            {
                "members": [c.to_dict() for c in changes],
                "hash_impact": [i.to_dict() for i in impacts],
                "lines": [line.to_dict() for line in lines],
            }
        )
        return
    for change in changes:
        if change.status.value != "unchanged":
            typer.echo(f"{change.status.value:<9} {change.name}")
    for impact in impacts:
        state = "Match" if impact.match else "Mismatch"
        bits = impact.comparison.differing_count if impact.comparison else "-"
        typer.echo(f"{state:<9} {impact.algorithm} {impact.member}  differing bits: {bits}")
    marks = {"equal": " ", "removed": "-", "added": "+"}
    for line in lines:
        typer.echo(f"{marks[line.op.value]} {line.text}")


@app.command()
def run(
    sources: Annotated[list[Path], typer.Argument(help="Source containers.")],
    mutations: Annotated[
        list[MutationId] | None, typer.Option("--mutation", help="Repeat; default all.")
    ] = None,
    hashes: Annotated[
        list[HashAlgorithm] | None, typer.Option("--hash", help="Repeat; default both.")
    ] = None,
    verifiers: Annotated[
        list[str] | None,
        typer.Option(
            "--verifier", help="Automated verifier key; repeat. Default: every healthy one."
        ),
    ] = None,
    signature_form: Annotated[
        SignatureForm | None, typer.Option(help="Profile form for unsigned sources.")
    ] = None,
    output_format: Annotated[ExportFormat, typer.Option("--format")] = ExportFormat.CSV,
    output: Annotated[Path | None, typer.Option(help="Write the export here.")] = None,
    out_dir: Annotated[
        Path | None, typer.Option(help="Also write mutated containers and recipes here.")
    ] = None,
) -> None:
    """Run mutations against automated verifiers and export every manifest."""
    adapters = {k: a for k, a in registry().items() if a.mode is AdapterMode.AUTOMATED}
    unknown = [key for key in verifiers or [] if key not in adapters]
    if unknown:
        raise _fail(f"no automated verifier named {', '.join(unknown)}")
    chosen: list[str] = []
    for key in verifiers or list(adapters):
        health = adapters[key].health()
        if health.ok:
            chosen.append(key)
        elif verifiers:
            raise _fail(f"{key} cannot run here: {health.detail}")
        else:
            typer.echo(f"Skipped verifier {key}: {health.detail}", err=True)
    profiles_by_source: dict[Path, Profile] = {}
    for path in sources:
        profiles_by_source[path] = _profile(_read(path), HashAlgorithm.SHA256, signature_form)
    forms = [p.signature_form for p in profiles_by_source.values()]
    if len(forms) != len(set(forms)):
        # One matrix per profile needs exactly one source per signature form.
        raise _fail("give at most one source per signature form")
    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
    manifests: list[tuple[str, RunManifest]] = []
    for path in sources:
        data = _read(path)
        for hash_algorithm in hashes or list(HashAlgorithm):
            profile = Profile(hash_algorithm, profiles_by_source[path].signature_form)
            for mutation in mutations or list(MutationId):
                try:
                    result = apply(prepare(MutationRequest(mutation, profile), data), data)
                except CoverageError as error:
                    typer.echo(f"Skipped {mutation.value} on {path.name}: {error}", err=True)
                    continue
                stem = f"{path.stem}-{mutation.value}-{profile.hash_algorithm.value}"
                if out_dir is not None:
                    _write(out_dir / f"{stem}.aff4l", result.data)
                    _write(out_dir / f"{stem}.recipe.json", result.recipe.to_json().encode())
                for key in chosen:
                    manifest = execute_run(adapters[key], result.recipe, result.data, profile)
                    manifests.append((f"{stem}-{key}", manifest))
    document = (
        to_csv(manifests)
        if output_format is ExportFormat.CSV
        else to_json({"sources": [p.name for p in sources]}, manifests)
    )
    if output is not None:
        _write(output, document.encode("utf-8"))
        typer.echo(f"Wrote {len(manifests)} runs to {output}")
    else:
        typer.echo(document, nl=False)


@app.command(name="execute-plan")
def execute_plan(
    plan: Annotated[Path, typer.Argument(help="Import plan JSON from the service.")],
    sources: Annotated[
        Path, typer.Argument(help="Directory with the run set's source containers.")
    ],
    output: Annotated[Path, typer.Option(help="Manifests JSON to import into the service.")],
) -> None:
    """Execute the runs the service cannot run itself, for import (ADR 0006).

    Each recipe is replayed on its source; the run is executed only when the
    replayed container is byte-identical to the service's mutated container.
    """
    try:
        items = read_plan(json.loads(_read(plan).decode("utf-8")))
    except (CoverageError, ValueError) as error:
        raise _fail(f"{plan} is not an import plan: {error}") from error
    if not sources.is_dir():
        raise _fail(f"{sources} is not a directory")
    by_digest: dict[str, bytes] = {}
    for path in sorted(p for p in sources.iterdir() if p.is_file()):
        data = _read(path)
        by_digest[container_digest(data)] = data
    adapters = registry()
    manifests = []
    for item in items:
        source = by_digest.get(item.source_digest)
        if source is None:
            raise _fail(f"run {item.run_id}: no file in {sources} has digest {item.source_digest}")
        try:
            manifest = execute_plan_item(item, source, adapters)
        except CoverageError as error:
            raise _fail(str(error)) from error
        manifests.append(manifest.to_dict())
        label = manifest.result.label if manifest.result else f"baseline {manifest.verdict.value}"
        typer.echo(f"run {item.run_id}: {item.verifier} {item.recipe.mutation.value} {label}")
    _write(output, json.dumps({"manifests": manifests}, indent=2).encode("utf-8"))
    typer.echo(f"Wrote {len(manifests)} manifests to {output}")


@app.command()
def matrix(
    export: Annotated[Path, typer.Argument(help="JSON written by `run --format json`.")],
    hash_algorithm: Annotated[HashAlgorithm, typer.Option("--hash")] = HashAlgorithm.SHA256,
    signature_form: Annotated[SignatureForm, typer.Option()] = SignatureForm.CMS,
) -> None:
    """Print the coverage matrix of an exported run set for one profile."""
    try:
        document = json.loads(_read(export).decode("utf-8"))
        manifests = [RunManifest.from_dict(r["manifest"]) for r in document["runs"]]
    except (ValueError, KeyError, TypeError) as error:
        raise _fail(f"{export} is not a run export: {error}") from error
    profile = Profile(hash_algorithm, signature_form)
    cells = [
        RunCell(
            mutation=m.mutation,
            verifier=m.verifier,
            profile=m.profile,
            source_digest=m.source_digest,
            run_id=None,
            result=m.result,
            baseline_verdict=m.baseline_verdict,
            manual=m.manual,
            capability_confirmed=m.capability_confirmed,
            finished_at=m.finished_at,
        )
        for m in manifests
    ]
    verifier_keys = list(dict.fromkeys(m.verifier for m in manifests))
    try:
        built = build_matrix(cells, verifier_keys, profile)
    except MixedSourcesError as error:
        raise _fail(str(error)) from error
    typer.echo("mutation  " + "  ".join(f"{v:<14}" for v in verifier_keys))
    for row in built.rows:
        marks = []
        for verifier in verifier_keys:
            cell = built.cells.get((row, verifier))
            if cell is None:
                marks.append("-")
            elif cell.baseline_verdict is not None:
                marks.append(cell.baseline_verdict.value.capitalize())
            elif cell.result is not None:
                marks.append(cell.result.label)
            else:
                marks.append(Verdict.ERROR.value)
        typer.echo(f"{row.value:<9} " + "  ".join(f"{mark:<14}" for mark in marks))
    for summary in built.column_summaries:
        note = "" if summary.counts else " (baseline not valid; not counted)"
        typer.echo(f"{summary.verifier}: {summary.detected} / {summary.supported} detected{note}")
