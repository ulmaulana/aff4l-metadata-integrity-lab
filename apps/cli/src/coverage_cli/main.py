"""coverage-lab: build, inspect, verify, mutate and run from a terminal (PRD F13).

A thin layer over coverage_core. Output is text for people, or CSV / JSON for
the research write-up and CI.
"""

import datetime as dt
import hashlib
import json
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any

import typer

from coverage_core import __version__
from coverage_core.ablation import (
    CONFIGS,
    AblationId,
    AblationTable,
    ablation_table,
    build_containers,
    execute,
    plan,
)
from coverage_core.adapters import VerifierAdapter, registry
from coverage_core.agreement import AgreementTable, compute_agreement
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
from coverage_core.errors import CoverageError, MutationNotApplicable
from coverage_core.export import to_csv, to_json
from coverage_core.inspector import inspect
from coverage_core.manual_import import (
    PlannedContainer,
    import_manual_runs,
    read_observations,
    resolve_verifier,
)
from coverage_core.mutations import (
    CATALOG,
    MutationId,
    MutationRequest,
    MutationResult,
    Recipe,
    apply,
    editable_fields,
    prepare,
    replay_stored,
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


def _configured_options(
    config: AblationId,
    evidence: tuple[EvidenceFile, ...],
    signature: SignatureChoice | None,
    secondary: bool | None,
    hashes: list[HashAlgorithm] | None,
    chain: Path | None,
    seed: str | None,
    container_name: str,
    key_type: KeyType,
) -> BuildOptions:
    spec = CONFIGS[config]
    if secondary is not None or hashes or chain is not None:
        raise _fail(
            f"--config {config.value} fixes the secondary store, the digests and the "
            "signature chain; do not combine it with --secondary, --hash or --chain"
        )
    if not spec.signed and signature not in (None, SignatureChoice.NONE):
        raise _fail(f"{config.value} ({spec.title}) has no signature")
    if spec.signed and signature is SignatureChoice.NONE:
        raise _fail(f"{config.value} ({spec.title}) is signed; choose --signature cms or raw")
    form = SignatureForm.RAW if signature is SignatureChoice.RAW else SignatureForm.CMS
    options = spec.build_options(form, seed=seed, files=evidence, key_type=key_type)
    return replace(options, container_name=container_name)


@app.command()
def build(
    output: Annotated[Path, typer.Argument(help="Container file to write.")],
    files: Annotated[
        list[Path] | None,
        typer.Option("--file", help="Evidence file; repeat. Default: the bundled samples."),
    ] = None,
    secondary: Annotated[
        bool | None, typer.Option(help="Write information.turtle.2. Default: yes.")
    ] = None,
    hashes: Annotated[
        list[HashAlgorithm] | None,
        typer.Option("--hash", help="Digest algorithm; repeat. Default: both."),
    ] = None,
    signature: Annotated[
        SignatureChoice | None,
        typer.Option(help="Signature form: cms (default), raw or none."),
    ] = None,
    config: Annotated[
        AblationId | None,
        typer.Option(
            "--config",
            help="Named ablation configuration A0 to A6 (docs/research gap.md section 6). "
            "It fixes the hash file, the signature and the secondary store; --signature "
            "then only picks the signature form (cms or raw) of a signed configuration.",
        ),
    ] = None,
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
    if config is not None:
        options = _configured_options(
            config,
            evidence,
            signature,
            secondary,
            hashes,
            chain,
            seed,
            name or output.name,
            key_type,
        )
    else:
        signature_options = None
        if signature is not SignatureChoice.NONE:
            material = None
            if chain is not None and key is not None:
                try:
                    material = load_signing_material(_read(chain), _read(key))
                except CoverageError as error:
                    raise _fail(str(error)) from error
            signature_options = SignatureOptions(
                SignatureForm((signature or SignatureChoice.CMS).value),
                material=material,
                key_type=key_type,
            )
        options = BuildOptions(
            files=evidence,
            container_name=name or output.name,
            secondary=True if secondary is None else secondary,
            hash_algorithms=tuple(hashes or (HashAlgorithm.SHA256, HashAlgorithm.SHA512)),
            signature=signature_options,
            seed=seed,
        )
    try:
        result = build_container(options)
    except (CoverageError, ValueError) as error:
        raise _fail(str(error)) from error
    _write(output, result.data)
    if output_format is Format.JSON:
        # hash_file tells A2 and A6 apart from a container whose hash file was kept.
        _emit({"path": str(output), **result.summary(), "hash_file": result.hash_file})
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


def run_stem(source: Path, mutation: MutationId, hash_algorithm: HashAlgorithm) -> str:
    """File stem of one mutated container and its recipe: <source stem>-<mutation>-<hash>.

    `run --out-dir` writes these names and `run --recipes` reads them. A recipe
    does not record the run profile, so with --recipes the hash profile of each
    run is the <hash> part of the name it was read from; the signature form is
    the source's own, as for every run.
    """
    return f"{source.stem}-{mutation.value}-{hash_algorithm.value}"


def _stored_mutation(
    directory: Path, stem: str, mutation: MutationId, source: bytes, profile: Profile
) -> MutationResult:
    """Replay <stem>.recipe.json and require <stem>.aff4l byte for byte."""
    recipe_path = directory / f"{stem}.recipe.json"
    container_path = directory / f"{stem}.aff4l"
    for path in (recipe_path, container_path):
        if not path.is_file():
            raise _fail(f"{path} is missing")
    try:
        recipe = Recipe.from_json(_read(recipe_path).decode("utf-8"))
    except (CoverageError, UnicodeDecodeError) as error:
        raise _fail(f"{recipe_path} is not a recipe: {error}") from error
    if recipe.mutation is not mutation:
        raise _fail(f"{recipe_path} holds a {recipe.mutation.value} recipe, not {mutation.value}")
    try:
        return replay_stored(recipe, source, profile, _read(container_path))
    except CoverageError as error:
        raise _fail(f"{recipe_path}: {error} ({container_path})") from error


def _never_stored(
    directory: Path,
    stem: str,
    mutation: MutationId,
    source_path: Path,
    source: bytes,
    profile: Profile,
) -> bool:
    """True when no file of <stem> exists because the mutation is not applicable to the
    source (ADR 0009): `run --out-dir` and `ablation` never write one. Such a mutation is
    skipped, as without --recipes; a missing file of an applicable mutation is an error."""
    if (directory / f"{stem}.recipe.json").exists() or (directory / f"{stem}.aff4l").exists():
        return False
    try:
        prepare(MutationRequest(mutation, profile), source)
    except MutationNotApplicable as error:
        typer.echo(f"Skipped {mutation.value} on {source_path.name}: {error}", err=True)
        return True
    except CoverageError:
        pass  # reported as a missing file by _stored_mutation
    return False


def _select_verifiers(verifiers: list[str] | None) -> tuple[dict[str, VerifierAdapter], list[str]]:
    """The automated adapters and the keys that can run here (all healthy ones by default)."""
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
    return adapters, chosen


@dataclass(frozen=True, slots=True)
class _PlannedRun:
    """One container of the plan: its source, profile, file stem and mutation result."""

    path: Path
    profile: Profile
    mutation: MutationId
    stem: str
    result: MutationResult


def _plan_runs(
    sources: list[Path],
    mutations: list[MutationId] | None,
    hashes: list[HashAlgorithm] | None,
    signature_form: SignatureForm | None,
    recipes: Path | None,
    out_dir: Path | None,
) -> list[_PlannedRun]:
    """Plan the runs and make their containers: replay stored recipes or prepare new ones."""
    if recipes is not None and not recipes.is_dir():
        raise _fail(f"{recipes} is not a directory")
    source_bytes = {path: _read(path) for path in sources}
    profiles_by_source: dict[Path, Profile] = {}
    for path, data in source_bytes.items():
        profiles_by_source[path] = _profile(data, HashAlgorithm.SHA256, signature_form)
    forms = [p.signature_form for p in profiles_by_source.values()]
    if len(forms) != len(set(forms)):
        # One matrix per profile needs exactly one source per signature form.
        raise _fail("give at most one source per signature form")
    plan = [
        (path, Profile(hash_algorithm, profiles_by_source[path].signature_form), mutation)
        for path in sources
        for hash_algorithm in hashes or list(HashAlgorithm)
        for mutation in mutations or list(MutationId)
    ]
    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
    planned: list[_PlannedRun] = []
    for path, profile, mutation in plan:
        data = source_bytes[path]
        stem = run_stem(path, mutation, profile.hash_algorithm)
        if recipes is not None:
            # Every stored recipe is checked before any verifier runs, so a missing or
            # differing file stops the command without a partial run set.
            if _never_stored(recipes, stem, mutation, path, data, profile):
                continue
            stored = _stored_mutation(recipes, stem, mutation, data, profile)
            result = apply(stored.recipe, data)
        else:
            try:
                result = apply(prepare(MutationRequest(mutation, profile), data), data)
            except CoverageError as error:
                typer.echo(f"Skipped {mutation.value} on {path.name}: {error}", err=True)
                continue
            if out_dir is not None:
                _write(out_dir / f"{stem}.aff4l", result.data)
                _write(out_dir / f"{stem}.recipe.json", result.recipe.to_json().encode())
        planned.append(_PlannedRun(path, profile, mutation, stem, result))
    return planned


def _execute_plan(
    sources: list[Path],
    mutations: list[MutationId] | None,
    hashes: list[HashAlgorithm] | None,
    adapters: dict[str, VerifierAdapter],
    chosen: list[str],
    signature_form: SignatureForm | None,
    recipes: Path | None,
    out_dir: Path | None,
) -> list[tuple[str, RunManifest]]:
    """Plan, optionally replay stored recipes, then run every chosen verifier."""
    manifests: list[tuple[str, RunManifest]] = []
    for item in _plan_runs(sources, mutations, hashes, signature_form, recipes, out_dir):
        for key in chosen:
            manifest = execute_run(
                adapters[key], item.result.recipe, item.result.data, item.profile
            )
            manifests.append((f"{item.stem}-{key}", manifest))
    return manifests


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
    recipes: Annotated[
        Path | None,
        typer.Option(
            help="Replay the recipes stored here (as --out-dir writes them) instead of "
            "preparing new mutations; each must reproduce its stored container byte for byte."
        ),
    ] = None,
    csv_output: Annotated[
        Path | None, typer.Option(help="Also write the runs as CSV here.")
    ] = None,
) -> None:
    """Run mutations against automated verifiers and export every manifest.

    With --recipes the runs use the stored mutated containers: each recipe is
    replayed on its source and must give its stored container byte for byte.
    """
    if recipes is not None and out_dir is not None:
        raise _fail("--recipes and --out-dir cannot be combined")
    adapters, chosen = _select_verifiers(verifiers)
    manifests = _execute_plan(
        sources, mutations, hashes, adapters, chosen, signature_form, recipes, out_dir
    )
    document = (
        to_csv(manifests)
        if output_format is ExportFormat.CSV
        else to_json({"sources": [p.name for p in sources]}, manifests)
    )
    if csv_output is not None:
        _write(csv_output, to_csv(manifests).encode("utf-8"))
        # With the export on stdout, the message must not end up inside it.
        typer.echo(f"Wrote {len(manifests)} runs to {csv_output}", err=output is None)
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


_EVIDENCE_LIMIT = 5 * 1024 * 1024  # the web form's limit for a screenshot
_IMAGE_SIGNATURES = (b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff")


def _screenshot_digest(directory: Path, name: str) -> str:
    """SHA-256 of one screenshot (PNG or JPEG, at most 5 MB) in the screenshot folder."""
    if Path(name).name != name or name in {".", ".."}:
        raise _fail(f"screenshot {name!r} must be a file name inside {directory}")
    data = _read(directory / name)
    if not data or len(data) > _EVIDENCE_LIMIT or not data.startswith(_IMAGE_SIGNATURES):
        raise _fail(f"screenshot {name} is not a PNG or JPEG image of at most 5 MB")
    return hashlib.sha256(data).hexdigest()


def _tool_versions(values: list[str], adapters: dict[str, VerifierAdapter]) -> dict[str, str]:
    versions: dict[str, str] = {}
    for value in values:
        name, separator, shown = value.partition("=")
        if not separator:
            raise _fail(f"--tool-version {value!r} must look like factum=<version shown>")
        try:
            versions[resolve_verifier(name.strip(), adapters)] = shown.strip()
        except CoverageError as error:
            raise _fail(str(error)) from error
    return versions


@app.command(name="import-manual")
def import_manual(
    table: Annotated[Path, typer.Argument(help="CSV of what the manual tools showed.")],
    sources: Annotated[list[Path], typer.Argument(help="Source containers.")],
    screenshots: Annotated[Path, typer.Option(help="Folder with the screenshots.")],
    recipes: Annotated[
        Path,
        typer.Option(
            help="Recipes and containers as `run --out-dir` wrote them; each is replayed "
            "and must reproduce its stored container byte for byte."
        ),
    ],
    tool_versions: Annotated[
        list[str],
        typer.Option(
            "--tool-version",
            help="Version the tool's About dialog shows, as <verifier>=<text>; repeat.",
        ),
    ],
    mutations: Annotated[
        list[MutationId] | None, typer.Option("--mutation", help="Repeat; default all.")
    ] = None,
    hashes: Annotated[
        list[HashAlgorithm] | None, typer.Option("--hash", help="Repeat; default both.")
    ] = None,
    signature_form: Annotated[
        SignatureForm | None, typer.Option(help="Profile form for unsigned sources.")
    ] = None,
    output_format: Annotated[ExportFormat, typer.Option("--format")] = ExportFormat.JSON,
    output: Annotated[Path | None, typer.Option(help="Write the export here.")] = None,
    csv_output: Annotated[
        Path | None, typer.Option(help="Also write the runs as CSV here.")
    ] = None,
) -> None:
    """Turn the results recorded from graphical tools (factum-rs, Gemino) into run manifests.

    One row of the table fills every run whose container has the same SHA-256. The
    export has the format of `run`, so `matrix` reads it. A run without a row stops the
    import, unless the verifier's baseline for that source and profile is not Valid
    (ADR 0002): those runs are not counted and are listed as not run.
    """
    adapters = registry()
    try:
        text = _read(table).decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise _fail(f"{table} is not UTF-8 text") from error
    if not screenshots.is_dir():
        raise _fail(f"{screenshots} is not a directory")
    versions = _tool_versions(tool_versions, adapters)
    planned = _plan_runs(sources, mutations, hashes, signature_form, recipes, None)
    try:
        observations = read_observations(text, adapters)
        outcome = import_manual_runs(
            [
                PlannedContainer(
                    item.stem,
                    item.path.name,
                    item.result.recipe,
                    container_digest(item.result.data),
                    item.profile,
                )
                for item in planned
            ],
            observations,
            adapters,
            tool_versions=versions,
            screenshot_sha256=lambda name: _screenshot_digest(screenshots, name),
            table_name=table.name,
        )
    except CoverageError as error:
        raise _fail(f"{table}: {error}") from error
    manifests = list(outcome.manifests)
    for run_id, reason in outcome.not_run:
        typer.echo(f"Not run {run_id}: {reason}", err=True)
    for row in outcome.unused:
        typer.echo(f"Row {row.row} ({row.verifier} {row.file}) matches no planned run", err=True)
    document = (
        to_csv(manifests)
        if output_format is ExportFormat.CSV
        else to_json({"sources": [p.name for p in sources]}, manifests)
    )
    if csv_output is not None:
        _write(csv_output, to_csv(manifests).encode("utf-8"))
        typer.echo(f"Wrote {len(manifests)} runs to {csv_output}", err=output is None)
    if output is not None:
        _write(output, document.encode("utf-8"))
        typer.echo(f"Wrote {len(manifests)} runs to {output}")
    else:
        typer.echo(document, nl=False)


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


def _write_tables(out_dir: Path, stem: str, table: AblationTable | AgreementTable) -> None:
    """The CSV, JSON and Markdown exports of one generated table."""
    _write(out_dir / f"{stem}.csv", table.to_csv().encode("utf-8"))
    _write(
        out_dir / f"{stem}.json",
        json.dumps(table.to_dict(), indent=2, ensure_ascii=False).encode("utf-8"),
    )
    _write(out_dir / f"{stem}.md", table.to_markdown().encode("utf-8"))


def _tag_repeat(document: dict[str, Any], index: int) -> dict[str, Any]:
    """Give each repeat's runs their own ids, so a disagreement names the run of each repeat."""
    for item in document["runs"]:
        item["run_id"] = f"{item['run_id']}-repeat{index}"
    return document


def _write_documents(out_dir: Path, documents: list[dict[str, Any]]) -> None:
    for index, document in enumerate(documents, start=1):
        _write(
            out_dir / f"runs-{index}.json",
            json.dumps(document, indent=2, ensure_ascii=False).encode("utf-8"),
        )


@app.command(name="ablation")
def ablation_command(
    out_dir: Annotated[Path, typer.Argument(help="Directory for containers, runs and tables.")],
    configs: Annotated[
        list[AblationId] | None,
        typer.Option("--config", help="Configuration A0 to A6; repeat. Default: all."),
    ] = None,
    forms: Annotated[
        list[SignatureForm] | None,
        typer.Option("--signature-form", help="Signature form; repeat. Default: both."),
    ] = None,
    hashes: Annotated[
        list[HashAlgorithm] | None, typer.Option("--hash", help="Profile digest; default both.")
    ] = None,
    mutations: Annotated[
        list[MutationId] | None, typer.Option("--mutation", help="Repeat; default all.")
    ] = None,
    verifiers: Annotated[
        list[str] | None,
        typer.Option("--verifier", help="Automated verifier key; repeat. Default: reference."),
    ] = None,
    seed: Annotated[str, typer.Option(help="Seed prefix for the containers.")] = "ablation",
    run_set_id: Annotated[str | None, typer.Option(help="Id recorded in every export.")] = None,
    repeats: Annotated[
        int, typer.Option(min=1, help="Run the plan this many times on the same bytes.")
    ] = 1,
) -> None:
    """Build every configuration, run the mutation catalog and export the ablation table (R5).

    Writes containers/, mutated/ (containers and recipes, readable by `run --recipes`),
    runs-<n>.json (every manifest with its configuration), ablation.csv/.json/.md and,
    with --repeats above 1, agreement.csv/.json/.md (R6). A mutation whose element the
    configuration does not contain is not run; it is listed as n/a (ADR 0009).
    """
    adapters, chosen = _select_verifiers(verifiers or ["reference"])
    chosen_adapters = {key: adapters[key] for key in chosen}
    identifier = run_set_id or f"ablation-{seed}"
    try:
        containers = build_containers(
            configs or list(AblationId), forms or list(SignatureForm), seed=seed
        )
        planned = plan(containers, hashes or list(HashAlgorithm), mutations)
    except (CoverageError, ValueError) as error:
        raise _fail(str(error)) from error
    (out_dir / "containers").mkdir(parents=True, exist_ok=True)
    for container in containers:
        _write(out_dir / "containers" / f"{container.name}.aff4l", container.data)
    (out_dir / "mutated").mkdir(parents=True, exist_ok=True)
    for item in planned:
        if item.recipe is not None and item.mutated is not None:
            _write(out_dir / "mutated" / f"{item.stem}.aff4l", item.mutated)
            _write(out_dir / "mutated" / f"{item.stem}.recipe.json", item.recipe.to_json().encode())
    documents: list[dict[str, Any]] = []
    for index in range(1, repeats + 1):
        run_set = {"id": identifier, "seed": seed, "repeat": index}
        document = execute(planned, chosen_adapters, run_set).to_document()
        documents.append(_tag_repeat(document, index) if repeats > 1 else document)
    _write_documents(out_dir, documents)
    try:
        table = ablation_table(documents[0])
    except ValueError as error:
        raise _fail(str(error)) from error
    _write_tables(out_dir, "ablation", table)
    if repeats > 1:
        _write_tables(out_dir, "agreement", compute_agreement(documents))
    typer.echo(f"Wrote {len(documents[0]['runs'])} runs x {repeats} to {out_dir}", err=True)
    typer.echo(table.to_markdown(), nl=False)


@app.command()
def repeat(
    sources: Annotated[list[Path], typer.Argument(help="Source containers.")],
    recipes: Annotated[
        Path, typer.Option(help="Stored recipes and mutated containers, as `run --out-dir` wrote.")
    ],
    out_dir: Annotated[Path, typer.Option(help="Directory for runs-<n>.json and agreement.*")],
    times: Annotated[int, typer.Option(min=2, help="Number of repeats.")] = 3,
    mutations: Annotated[
        list[MutationId] | None, typer.Option("--mutation", help="Repeat; default all.")
    ] = None,
    hashes: Annotated[
        list[HashAlgorithm] | None, typer.Option("--hash", help="Repeat; default both.")
    ] = None,
    verifiers: Annotated[
        list[str] | None, typer.Option("--verifier", help="Automated verifier key; repeat.")
    ] = None,
    signature_form: Annotated[
        SignatureForm | None, typer.Option(help="Profile form for unsigned sources.")
    ] = None,
    run_set_id: Annotated[str | None, typer.Option(help="Id recorded in every export.")] = None,
) -> None:
    """Run one plan several times on the same stored containers and report agreement (R6).

    Every pass replays the stored recipes, so the mutated bytes are identical
    in all repeats. Writes runs-<n>.json and agreement.csv/.json/.md.
    """
    adapters, chosen = _select_verifiers(verifiers)
    identifier = run_set_id or "repeatability"
    documents: list[dict[str, Any]] = []
    for index in range(1, times + 1):
        manifests = _execute_plan(
            sources, mutations, hashes, adapters, chosen, signature_form, recipes, None
        )
        counted = len(manifests)
        documents.append(
            _tag_repeat(
                json.loads(
                    to_json(
                        {
                            "id": identifier,
                            "purpose": "repeatability",
                            "repeat": index,
                            "sources": [p.name for p in sources],
                        },
                        manifests,
                    )
                ),
                index,
            )
        )
    out_dir.mkdir(parents=True, exist_ok=True)
    _write_documents(out_dir, documents)
    table = compute_agreement(documents)
    _write_tables(out_dir, "agreement", table)
    typer.echo(f"Wrote {times} repeats of {counted} runs to {out_dir}", err=True)
    typer.echo(table.to_markdown(), nl=False)


@app.command()
def agreement(
    exports: Annotated[
        list[Path], typer.Argument(help="Run exports of the repeats (two or more).")
    ],
    out_dir: Annotated[
        Path | None, typer.Option(help="Write agreement.csv/.json/.md here.")
    ] = None,
) -> None:
    """Per-cell agreement between repeated run exports (R6). Prints Markdown."""
    documents = []
    for path in exports:
        try:
            document = json.loads(_read(path).decode("utf-8"))
            document["runs"]
        except (ValueError, KeyError, TypeError) as error:
            raise _fail(f"{path} is not a run export: {error}") from error
        documents.append(document)
    try:
        table = compute_agreement(documents)
    except (ValueError, KeyError, TypeError) as error:
        raise _fail(str(error)) from error
    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
        _write_tables(out_dir, "agreement", table)
    typer.echo(table.to_markdown(), nl=False)
