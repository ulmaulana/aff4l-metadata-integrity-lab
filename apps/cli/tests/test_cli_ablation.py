"""CLI tests for the ablation configurations, the ablation table and repeatability."""

import csv
import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from coverage_cli.main import app
from coverage_core.spec import SPEC_REVISION
from coverage_core.zipio import read_container

runner = CliRunner()


def _members(path: Path) -> set[str]:
    return set(read_container(path.read_bytes()).names)


@pytest.mark.parametrize(
    ("config", "hash_file", "signature", "secondary"),
    [
        ("A0", True, True, True),
        ("A1", True, False, True),
        ("A2", False, True, True),
        ("A3", True, True, True),
        ("A4", True, True, True),
        ("A5", True, True, False),
        ("A6", False, False, False),
    ],
)
def test_build_config_makes_the_named_configuration(
    tmp_path: Path, config: str, hash_file: bool, signature: bool, secondary: bool
) -> None:
    path = tmp_path / f"{config}.aff4l"
    args = ["build", str(path), "--config", config, "--key-type", "ecdsa-p256", "--format", "json"]
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    members = _members(path)
    assert ("information.turtle.hashes" in members) is hash_file
    assert ("information.turtle.sig" in members) is signature
    assert ("information.turtle.2" in members) is secondary
    summary = json.loads(result.output)
    assert (summary["signature_form"] is not None) is signature
    assert summary["hash_file"] is hash_file


def test_build_config_signature_form_and_hash_set(tmp_path: Path) -> None:
    raw = tmp_path / "raw.aff4l"
    result = runner.invoke(
        app, ["build", str(raw), "--config", "A3", "--signature", "raw", "--format", "json"]
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["signature_form"] == "raw"
    hashes = read_container(raw.read_bytes()).data("information.turtle.hashes")
    assert hashes is not None and b"SHA256" in hashes and b"SHA512" not in hashes


def test_build_config_rejects_conflicting_options(tmp_path: Path) -> None:
    path = tmp_path / "x.aff4l"
    for extra, message in (
        (["--no-secondary"], "do not combine"),
        (["--hash", "sha256"], "do not combine"),
        (["--signature", "none"], "is signed"),
    ):
        result = runner.invoke(app, ["build", str(path), "--config", "A0", *extra])
        assert result.exit_code == 2 and message in result.output, extra
    result = runner.invoke(app, ["build", str(path), "--config", "A6", "--signature", "raw"])
    assert result.exit_code == 2 and "has no signature" in result.output
    assert not path.exists()


@pytest.fixture(scope="module")
def ablation_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("ablation")
    result = runner.invoke(
        app,
        [
            "ablation",
            str(out),
            "--config", "A0",
            "--config", "A2",
            "--config", "A6",
            "--signature-form", "cms",
            "--hash", "sha256",
            "--mutation", "M12",
            "--mutation", "M1",
            "--mutation", "M5",
            "--mutation", "M7",
            "--seed", "cli-test",
            "--repeats", "2",
        ],
    )  # fmt: skip
    assert result.exit_code == 0, result.output
    return out


def test_ablation_writes_containers_runs_and_tables(ablation_dir: Path) -> None:
    containers = sorted(p.name for p in (ablation_dir / "containers").glob("*.aff4l"))
    assert containers == ["A0-cms.aff4l", "A2-cms.aff4l", "A6-cms.aff4l"]
    mutated = {p.name for p in (ablation_dir / "mutated").glob("*.recipe.json")}
    assert "A0-cms-M5-sha256.recipe.json" in mutated
    assert "A2-cms-M5-sha256.recipe.json" not in mutated  # not applicable: never prepared
    for name in ("ablation.csv", "ablation.json", "ablation.md", "runs-1.json", "runs-2.json"):
        assert (ablation_dir / name).is_file(), name
    document = json.loads((ablation_dir / "runs-1.json").read_text())
    assert document["run_set"]["purpose"] == "ablation"
    run = document["runs"][0]
    assert run["configuration"]["id"] in {"A0", "A2", "A6"}
    assert run["run_id"].endswith("-repeat1")
    assert {n["mutation"] for n in document["not_applicable"]} == {"M5", "M7"}
    rows = list(csv.DictReader((ablation_dir / "ablation.csv").open(encoding="utf-8")))
    assert {r["spec_revision"] for r in rows} == {SPEC_REVISION}
    assert all(r["exported_at"] and r["verifier_version"] for r in rows)
    markdown = (ablation_dir / "ablation.md").read_text()
    assert "n/a" in markdown and "| M12 (baseline) |" in markdown


def test_ablation_repeats_write_agreement(ablation_dir: Path) -> None:
    exported = json.loads((ablation_dir / "agreement.json").read_text())
    assert exported["repeats"] == 2
    assert exported["run_set"]["purpose"] == "repeatability"
    assert exported["disagreements"] == []  # the reference verifier is deterministic
    assert (ablation_dir / "agreement.csv").is_file()
    assert "None: every cell" in (ablation_dir / "agreement.md").read_text()


def test_agreement_command_over_ablation_exports(ablation_dir: Path, tmp_path: Path) -> None:
    out = tmp_path / "agreement"
    result = runner.invoke(
        app,
        [
            "agreement",
            str(ablation_dir / "runs-1.json"),
            str(ablation_dir / "runs-2.json"),
            "--out-dir",
            str(out),
        ],
    )
    assert result.exit_code == 0, result.output
    assert "# Repeatability (R6)" in result.output
    assert {p.suffix for p in out.iterdir()} == {".csv", ".json", ".md"}


def test_agreement_command_errors(ablation_dir: Path, tmp_path: Path) -> None:
    one = runner.invoke(app, ["agreement", str(ablation_dir / "runs-1.json")])
    assert one.exit_code == 2 and "at least two" in one.output
    bad = tmp_path / "bad.json"
    bad.write_text("{}")
    result = runner.invoke(app, ["agreement", str(bad), str(bad)])
    assert result.exit_code == 2 and "is not a run export" in result.output


def test_agreement_command_reports_a_disagreement(ablation_dir: Path, tmp_path: Path) -> None:
    # The second export is the first with one result edited in the file, a FIXTURE for
    # the report format only; no verifier produced it.
    first = json.loads((ablation_dir / "runs-1.json").read_text())
    second = json.loads((ablation_dir / "runs-2.json").read_text())
    target = next(r for r in second["runs"] if r["manifest"]["mutation"] == "M1")
    target["manifest"]["result"] = "missed"
    (tmp_path / "a.json").write_text(json.dumps(first))
    (tmp_path / "b.json").write_text(json.dumps(second))
    result = runner.invoke(app, ["agreement", str(tmp_path / "a.json"), str(tmp_path / "b.json")])
    assert result.exit_code == 0, result.output
    assert "## Disagreements" in result.output
    assert target["run_id"] in result.output
    assert "None: every cell" not in result.output


def test_repeat_runs_stored_recipes_and_reports_agreement(
    ablation_dir: Path, tmp_path: Path
) -> None:
    out = tmp_path / "repeat"
    result = runner.invoke(
        app,
        [
            "repeat",
            str(ablation_dir / "containers" / "A0-cms.aff4l"),
            "--recipes", str(ablation_dir / "mutated"),
            "--out-dir", str(out),
            "--mutation", "M12",
            "--mutation", "M1",
            "--mutation", "M5",
            "--mutation", "M7",
            "--hash", "sha256",
            "--verifier", "reference",
            "--run-set-id", "repeat-test",
        ],
    )  # fmt: skip
    assert result.exit_code == 0, result.output
    for index in (1, 2, 3):
        document = json.loads((out / f"runs-{index}.json").read_text())
        assert document["run_set"]["purpose"] == "repeatability"
        assert len(document["runs"]) == 4
        assert document["runs"][0]["run_id"].endswith(f"-repeat{index}")
    table = json.loads((out / "agreement.json").read_text())
    assert table["repeats"] == 3
    assert table["run_set"]["id"] == "repeat-test"
    assert [s["agreeing"] for s in table["summaries"]] == [4]
    assert (out / "agreement.csv").is_file() and (out / "agreement.md").is_file()
    # The stored mutated container is what ran: its digest is the stored file's digest.
    stored = (ablation_dir / "mutated" / "A0-cms-M1-sha256.aff4l").read_bytes()
    from coverage_core.digests import container_digest

    manifest = next(r for r in document["runs"] if r["manifest"]["mutation"] == "M1")["manifest"]
    assert manifest["container_digest"] == container_digest(stored)


def test_repeat_skips_not_applicable_mutations_of_an_ablation_container(
    ablation_dir: Path, tmp_path: Path
) -> None:
    # A2 has no hash file, so the ablation never stored an M5 recipe for it.
    out = tmp_path / "repeat"
    args = [
        "repeat",
        str(ablation_dir / "containers" / "A2-cms.aff4l"),
        "--recipes", str(ablation_dir / "mutated"),
        "--out-dir", str(out),
        "--times", "2",
        "--mutation", "M12",
        "--mutation", "M1",
        "--mutation", "M5",
        "--hash", "sha256",
        "--verifier", "reference",
    ]  # fmt: skip
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    assert "Skipped M5 on A2-cms.aff4l" in result.output
    document = json.loads((out / "runs-1.json").read_text())
    assert sorted(r["manifest"]["mutation"] for r in document["runs"]) == ["M1", "M12"]


def test_repeat_still_fails_on_a_missing_recipe_of_an_applicable_mutation(
    ablation_dir: Path, tmp_path: Path
) -> None:
    recipes = tmp_path / "mutated"
    recipes.mkdir()
    for path in (ablation_dir / "mutated").glob("A0-cms-M12-sha256.*"):
        (recipes / path.name).write_bytes(path.read_bytes())
    args = [
        "repeat",
        str(ablation_dir / "containers" / "A0-cms.aff4l"),
        "--recipes", str(recipes),
        "--out-dir", str(tmp_path / "out"),
        "--mutation", "M12",
        "--mutation", "M1",
        "--hash", "sha256",
        "--verifier", "reference",
    ]  # fmt: skip
    result = runner.invoke(app, args)
    assert result.exit_code == 2
    assert "A0-cms-M1-sha256.recipe.json is missing" in result.output
    assert not (tmp_path / "out").exists()


def test_repeat_needs_at_least_two_passes(ablation_dir: Path, tmp_path: Path) -> None:
    result = runner.invoke(
        app,
        [
            "repeat",
            str(ablation_dir / "containers" / "A0-cms.aff4l"),
            "--recipes", str(ablation_dir / "mutated"),
            "--out-dir", str(tmp_path),
            "--times", "1",
        ],
    )  # fmt: skip
    assert result.exit_code == 2
