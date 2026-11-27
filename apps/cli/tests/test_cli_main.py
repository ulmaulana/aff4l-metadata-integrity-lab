import csv
import io
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from coverage_cli.main import app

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
