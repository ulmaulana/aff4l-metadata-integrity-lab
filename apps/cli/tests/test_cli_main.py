import csv
import hashlib
import io
import json
import shutil
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner, Result

from coverage_cli import main
from coverage_cli.main import app
from coverage_core.adapters import Aff4ForensicAdapter
from coverage_core.export import to_csv
from coverage_core.mutations import Recipe
from coverage_core.runs import RunManifest
from coverage_core.spec import SPEC_REVISION

runner = CliRunner()


@pytest.fixture
def source(tmp_path: Path) -> Path:
    path = tmp_path / "reference.aff4l"
    result = runner.invoke(
        app, ["build", str(path), "--signature", "raw", "--key-type", "ecdsa-p256", "--seed", "cli"]
    )
    assert result.exit_code == 0, result.output
    return path


def test_version() -> None:
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert result.output.startswith("coverage-lab ")


def test_build_json_and_inspect(tmp_path: Path) -> None:
    path = tmp_path / "unsigned.aff4l"
    result = runner.invoke(app, ["build", str(path), "--signature", "none", "--format", "json"])
    assert result.exit_code == 0, result.output
    summary = json.loads(result.output)
    assert summary["signature_form"] is None
    inspected = runner.invoke(app, ["inspect", str(path), "--format", "json"])
    assert json.loads(inspected.output)["digest"] == summary["digest"]
    text = runner.invoke(app, ["inspect", str(path)])
    assert "primary_metadata" in text.output


def test_build_from_files(tmp_path: Path) -> None:
    evidence = tmp_path / "notes.txt"
    evidence.write_text("fixture text for the CLI test\n")
    path = tmp_path / "files.aff4l"
    result = runner.invoke(
        app, ["build", str(path), "--file", str(evidence), "--signature", "none", "--no-secondary"]
    )
    assert result.exit_code == 0, result.output
    assert "information.turtle.2" not in runner.invoke(app, ["inspect", str(path)]).output


def test_verify_exit_codes(source: Path, tmp_path: Path) -> None:
    assert runner.invoke(app, ["verify", str(source)]).exit_code == 0
    mutated = tmp_path / "m1.aff4l"
    assert (
        runner.invoke(app, ["mutate", str(source), str(mutated), "--mutation", "M1"]).exit_code == 0
    )
    result = runner.invoke(app, ["verify", str(mutated), "--format", "json"])
    assert result.exit_code == 1
    assert json.loads(result.output)["valid"] is False


def test_mutate_and_replay_are_identical(source: Path, tmp_path: Path) -> None:
    first = tmp_path / "m8.aff4l"
    recipe = tmp_path / "m8.json"
    result = runner.invoke(
        app,
        ["mutate", str(source), str(first), "--mutation", "M8", "--recipe-out", str(recipe)],
    )
    assert result.exit_code == 0, result.output
    assert "information.turtle.sig" in result.output
    second = tmp_path / "m8-replay.aff4l"
    assert runner.invoke(app, ["replay", str(source), str(recipe), str(second)]).exit_code == 0
    assert first.read_bytes() == second.read_bytes()


def test_fields_catalog_and_diff(source: Path, tmp_path: Path) -> None:
    listing = runner.invoke(
        app, ["fields", str(source), "information.turtle.2", "--format", "json"]
    )
    entries = json.loads(listing.output)
    target = next(e for e in entries if e["predicate"].endswith("fileName"))
    mutated = tmp_path / "m3.aff4l"
    result = runner.invoke(
        app,
        [
            "mutate",
            str(source),
            str(mutated),
            "--mutation",
            "M3",
            "--field",
            str(target["index"]),
            "--value",
            "renamed.txt",
        ],
    )
    assert result.exit_code == 0, result.output
    diff = runner.invoke(
        app, ["diff", str(source), str(mutated), "--member", "information.turtle.2"]
    )
    assert "Mismatch" in diff.output
    assert "renamed.txt" in diff.output
    catalog = runner.invoke(app, ["catalog", "--format", "json"])
    assert len(json.loads(catalog.output)) == 12


def test_run_and_matrix(source: Path, tmp_path: Path) -> None:
    export = tmp_path / "runs.json"
    result = runner.invoke(
        app,
        [
            "run",
            str(source),
            "--hash",
            "sha256",
            "--verifier",
            "reference",
            "--format",
            "json",
            "--output",
            str(export),
            "--out-dir",
            str(tmp_path / "mutated"),
        ],
    )
    assert result.exit_code == 0, result.output
    document = json.loads(export.read_text())
    assert len(document["runs"]) == 12
    assert len(list((tmp_path / "mutated").glob("*.recipe.json"))) == 12
    matrix = runner.invoke(app, ["matrix", str(export), "--signature-form", "raw"])
    assert matrix.exit_code == 0, matrix.output
    assert "reference: 9 / 11 detected" in matrix.output
    assert "Valid" in matrix.output


def test_run_csv_to_stdout(source: Path) -> None:
    result = runner.invoke(app, ["run", str(source), "--mutation", "M1", "--hash", "sha512"])
    assert result.exit_code == 0, result.output
    rows = list(csv.DictReader(io.StringIO(result.stdout)))
    assert rows[0]["result"] == "detected"
    assert rows[0]["hash_algorithm"] == "sha512"


def test_execute_plan_writes_importable_manifests(source: Path, tmp_path: Path) -> None:
    from coverage_core.digests import container_digest
    from coverage_core.mutations import MutationId, MutationRequest, apply, prepare
    from coverage_core.profile import Profile
    from coverage_core.spec import HashAlgorithm, SignatureForm

    data = source.read_bytes()
    profile = Profile(HashAlgorithm.SHA256, SignatureForm.RAW)
    recipe = prepare(MutationRequest(MutationId.M12, profile), data)
    plan = {
        "run_set_id": 1,
        "items": [
            {
                "run_id": 3,
                "verifier": "reference",
                "verifier_version": "1.0.0",
                "profile": profile.to_dict(),
                "recipe": recipe.to_dict(),
                "source_digest": container_digest(data),
                "mutated_digest": apply(recipe, data).digest,
            }
        ],
    }
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan))
    sources = tmp_path / "sources"
    sources.mkdir()
    (sources / "source.aff4l").write_bytes(data)
    output = tmp_path / "manifests.json"
    result = runner.invoke(
        app, ["execute-plan", str(plan_path), str(sources), "--output", str(output)]
    )
    assert result.exit_code == 0, result.output
    manifests = json.loads(output.read_text())["manifests"]
    assert manifests[0]["baseline_verdict"] == "valid"
    missing = runner.invoke(
        app, ["execute-plan", str(plan_path), str(tmp_path / "empty"), "--output", str(output)]
    )
    assert missing.exit_code == 2


def test_errors_are_reported(tmp_path: Path, source: Path) -> None:
    missing = runner.invoke(app, ["inspect", str(tmp_path / "absent.aff4l")])
    assert missing.exit_code == 2
    lonely = runner.invoke(app, ["build", str(tmp_path / "x.aff4l"), "--chain", str(source)])
    assert lonely.exit_code == 2
    unknown = runner.invoke(app, ["run", str(source), "--verifier", "nobody"])
    assert unknown.exit_code == 2
    not_zip = tmp_path / "plain.txt"
    not_zip.write_text("not a container")
    assert runner.invoke(app, ["verify", str(not_zip)]).exit_code == 2


# --- run --recipes: the stored mutated containers, not new ones ---------------------


@pytest.fixture
def stored(source: Path, tmp_path: Path) -> Path:
    """Fixture recipes and mutated containers written by `run --out-dir` (24 runs)."""
    directory = tmp_path / "stored"
    result = runner.invoke(
        app,
        [
            "run",
            str(source),
            "--verifier",
            "reference",
            "--format",
            "json",
            "--output",
            str(tmp_path / "generated.json"),
            "--out-dir",
            str(directory),
        ],
    )
    assert result.exit_code == 0, result.output
    assert len(list(directory.glob("*.recipe.json"))) == 24
    return directory


def _replay_run(source: Path, stored: Path, export: Path, *extra: str) -> Result:
    return runner.invoke(
        app,
        [
            "run",
            str(source),
            "--recipes",
            str(stored),
            "--format",
            "json",
            "--output",
            str(export),
            *extra,
        ],
    )


def test_run_recipes_uses_the_stored_m8_bytes(source: Path, stored: Path, tmp_path: Path) -> None:
    export = tmp_path / "replayed.json"
    result = _replay_run(
        source, stored, export, "--mutation", "M8", "--hash", "sha256", "--verifier", "reference"
    )
    assert result.exit_code == 0, result.output
    (run,) = json.loads(export.read_text(encoding="utf-8"))["runs"]
    manifest = run["manifest"]
    recipe = Recipe.from_json((stored / "reference-M8-sha256.recipe.json").read_text("utf-8"))
    stored_bytes = (stored / "reference-M8-sha256.aff4l").read_bytes()
    assert run["run_id"] == "reference-M8-sha256-reference"
    assert manifest["container_digest"] == hashlib.sha256(stored_bytes).hexdigest()
    assert manifest["recipe"] == recipe.to_dict()
    assert manifest["recipe_digest"] == recipe.digest
    assert manifest["source_digest"] == hashlib.sha256(source.read_bytes()).hexdigest()
    assert manifest["spec_revision"] == SPEC_REVISION
    assert manifest["sandboxed"] is False
    assert manifest["profile"] == {"hash_algorithm": "sha256", "signature_form": "raw"}
    # Without --recipes, M8 prepares a fresh chain: other bytes, so other runs.
    fresh = runner.invoke(
        app,
        ["run", str(source), "--mutation", "M8", "--hash", "sha256", "--verifier", "reference"],
    )
    assert fresh.exit_code == 0, fresh.output
    (row,) = csv.DictReader(io.StringIO(fresh.stdout))
    assert row["container_digest"] != manifest["container_digest"]


def test_run_recipes_repeats_the_generating_run_and_writes_csv(
    source: Path, stored: Path, tmp_path: Path
) -> None:
    export = tmp_path / "replayed.json"
    table = tmp_path / "replayed.csv"
    result = _replay_run(
        source, stored, export, "--verifier", "reference", "--csv-output", str(table)
    )
    assert result.exit_code == 0, result.output
    generated = {
        r["run_id"]: r["manifest"]
        for r in json.loads((tmp_path / "generated.json").read_text(encoding="utf-8"))["runs"]
    }
    replayed = json.loads(export.read_text(encoding="utf-8"))["runs"]
    assert [r["run_id"] for r in replayed] == list(generated)
    for run in replayed:
        before = generated[run["run_id"]]
        for key in (
            "mutation",
            "profile",
            "recipe_digest",
            "source_digest",
            "container_digest",
            "verifier_version",
            "verdict",
            "result",
            "baseline_verdict",
        ):
            assert run["manifest"][key] == before[key], (run["run_id"], key)
    manifests = [(r["run_id"], RunManifest.from_dict(r["manifest"])) for r in replayed]
    assert table.read_bytes().decode("utf-8") == to_csv(manifests)


def test_run_recipes_takes_the_hash_profile_from_the_file_name(
    source: Path, stored: Path, tmp_path: Path
) -> None:
    export = tmp_path / "replayed.json"
    result = _replay_run(source, stored, export, "--mutation", "M10", "--verifier", "reference")
    assert result.exit_code == 0, result.output
    runs = json.loads(export.read_text(encoding="utf-8"))["runs"]
    # M10 removes the SHA-512 digests only: the same recipe and bytes in both
    # files, classified under the profile each file name gives.
    assert [r["run_id"] for r in runs] == [
        "reference-M10-sha256-reference",
        "reference-M10-sha512-reference",
    ]
    assert [r["manifest"]["profile"]["hash_algorithm"] for r in runs] == ["sha256", "sha512"]
    assert runs[0]["manifest"]["recipe_digest"] == runs[1]["manifest"]["recipe_digest"]
    assert [r["manifest"]["result"] for r in runs] == ["missed", "detected"]
    # An M5 recipe edits the digest of its own profile, so it cannot stand in
    # for the other hash profile.
    for suffix in (".recipe.json", ".aff4l"):
        shutil.copyfile(
            stored / f"reference-M5-sha512{suffix}", stored / f"reference-M5-sha256{suffix}"
        )
    refused = _replay_run(source, stored, export, "--mutation", "M5", "--hash", "sha256")
    assert refused.exit_code == 2
    assert "reference-M5-sha256.recipe.json" in refused.output
    assert "edits the sha512 digest, but the run profile is sha256" in refused.output


@pytest.mark.parametrize(
    ("damage", "message"),
    [
        ("tampered", "not byte-identical to the stored mutated container"),
        ("missing-recipe", "reference-M8-sha512.recipe.json is missing"),
        ("missing-container", "reference-M8-sha512.aff4l is missing"),
        ("wrong-mutation", "holds a M1 recipe, not M8"),
    ],
)
def test_run_recipes_fails_without_a_partial_export(
    source: Path, stored: Path, tmp_path: Path, damage: str, message: str
) -> None:
    recipe = stored / "reference-M8-sha512.recipe.json"
    container = stored / "reference-M8-sha512.aff4l"
    if damage == "tampered":
        data = bytearray(container.read_bytes())
        data[len(data) // 2] ^= 0x01
        container.write_bytes(bytes(data))
    elif damage == "missing-recipe":
        recipe.unlink()
    elif damage == "missing-container":
        container.unlink()
    else:
        shutil.copyfile(stored / "reference-M1-sha512.recipe.json", recipe)
    export = tmp_path / "replayed.json"
    table = tmp_path / "replayed.csv"
    result = _replay_run(
        source, stored, export, "--verifier", "reference", "--csv-output", str(table)
    )
    assert result.exit_code == 2
    assert message in result.output
    assert "reference-M8-sha512" in result.output
    assert not export.exists()
    assert not table.exists()


def test_run_recipes_refuses_another_source(stored: Path, tmp_path: Path) -> None:
    other = tmp_path / "other" / "reference.aff4l"
    other.parent.mkdir()
    built = runner.invoke(
        app, ["build", str(other), "--signature", "raw", "--key-type", "ecdsa-p256"]
    )
    assert built.exit_code == 0, built.output
    result = _replay_run(other, stored, tmp_path / "replayed.json", "--verifier", "reference")
    assert result.exit_code == 2
    assert "does not match the recipe's source digest" in result.output


def test_run_recipes_option_errors(source: Path, stored: Path, tmp_path: Path) -> None:
    both = runner.invoke(
        app, ["run", str(source), "--recipes", str(stored), "--out-dir", str(tmp_path / "x")]
    )
    assert both.exit_code == 2
    assert "cannot be combined" in both.output
    absent = runner.invoke(app, ["run", str(source), "--recipes", str(tmp_path / "absent")])
    assert absent.exit_code == 2
    assert "is not a directory" in absent.output


# SYNTHETIC TEST DOUBLE of tools/aff4-forensic-harness for the CLI tests, like
# the one in packages/core/tests/test_core_third_party_adapters.py. It prints
# made-up, contract-shaped JSON with the verdict given as its first argument.
# It is NOT aff4-forensic and its output says nothing about aff4-forensic.
HARNESS_DOUBLE = """\
import json
import sys

verdict = sys.argv[1]
note = "synthetic test double, not aff4-forensic output"
checks = [{"name": "audit_image", "outcome": "completed", "detail": note}]
if verdict == "invalid":
    checks.append({"name": "AFF4-HASH-MISMATCH", "outcome": "finding", "detail": note})
print(json.dumps({
    "harness_version": "0.1.0",
    "library": "aff4-forensic",
    "library_version": "0.1.2",
    "verdict": verdict,
    "checks": checks,
    "error": None,
}))
"""


def test_run_recipes_with_aff4_forensic_keeps_the_baseline_gate(
    source: Path, stored: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = tmp_path / "synthetic_harness_double.py"
    script.write_text(HARNESS_DOUBLE, encoding="utf-8")
    double = Aff4ForensicAdapter((sys.executable, "-I", str(script), "invalid"))
    monkeypatch.setattr(main, "registry", lambda: {double.key: double})
    export = tmp_path / "replayed.json"
    result = _replay_run(source, stored, export, "--verifier", "aff4-forensic", "--hash", "sha256")
    assert result.exit_code == 0, result.output
    runs = json.loads(export.read_text(encoding="utf-8"))["runs"]
    assert len(runs) == 12
    for run in runs:
        manifest = run["manifest"]
        stem = run["run_id"].removesuffix("-aff4-forensic")
        assert manifest["verifier"] == "aff4-forensic"
        assert manifest["verifier_version"] == "0.1.2"
        stored_bytes = (stored / f"{stem}.aff4l").read_bytes()
        assert manifest["container_digest"] == hashlib.sha256(stored_bytes).hexdigest()
    baseline = next(r["manifest"] for r in runs if r["manifest"]["mutation"] == "M12")
    assert baseline["baseline_verdict"] == "invalid"
    assert baseline["result"] is None
    # ADR 0002: a baseline that is not Valid keeps the verifier's runs from counting.
    matrix = runner.invoke(app, ["matrix", str(export), "--signature-form", "raw"])
    assert matrix.exit_code == 0, matrix.output
    assert "(baseline not valid; not counted)" in matrix.output
    assert "Invalid" in matrix.output
