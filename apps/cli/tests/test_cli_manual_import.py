"""`import-manual`: results recorded from graphical tools become run manifests.

Every verdict, message and screenshot below is a FIXTURE written by the test. They are
not observations of factum-rs or Gemino and mean nothing about either tool.
"""

import csv
import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner, Result

from coverage_cli.main import app
from coverage_core.manual_import import COLUMNS

runner = CliRunner()

PNG = b"\x89PNG\r\n\x1a\n" + b"FIXTURE screenshot"
FACTUM_VERSION = "factum=Factum 2.6.0"
GEMINO_VERSION = "gemino=v2.11.0"

Shown = Callable[[str], tuple[str, str]]  # file stem -> (verdict_shown, message_shown)


@pytest.fixture
def source(tmp_path: Path) -> Path:
    path = tmp_path / "reference.aff4l"
    result = runner.invoke(
        app, ["build", str(path), "--signature", "raw", "--key-type", "ecdsa-p256", "--seed", "mi"]
    )
    assert result.exit_code == 0, result.output
    return path


@pytest.fixture
def stored(source: Path, tmp_path: Path) -> Path:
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
    return directory


def _unique(stored: Path) -> dict[str, list[str]]:
    """Container SHA-256 -> stems of the stored containers with those bytes."""
    groups: dict[str, list[str]] = {}
    for path in sorted(stored.glob("*.aff4l")):
        groups.setdefault(hashlib.sha256(path.read_bytes()).hexdigest(), []).append(path.stem)
    return groups


def _fixture_verdict(stem: str) -> tuple[str, str]:
    """FIXTURE verdicts in factum's wording: the baseline passes, M1 fails, the rest pass."""
    if "-M1-" in stem:
        return "\u2717 1 failures", "FIXTURE failure text"
    return "\u2713 3 files verified", "FIXTURE ok"


def _write_table(
    path: Path,
    stored: Path,
    verifier: str,
    shown: Shown = _fixture_verdict,
    *,
    skip: Callable[[str], bool] = lambda stem: False,
    append: bool = False,
) -> None:
    rows = []
    for digest, stems in _unique(stored).items():
        if skip(stems[0]):
            continue
        verdict, message = shown(stems[0])
        rows.append([verifier, f"{stems[0]}.aff4l", digest, verdict, message, f"{stems[0]}.png"])
    mode = "a" if append else "w"
    with path.open(mode, newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        if not append:
            writer.writerow(COLUMNS)
        writer.writerows(rows)


@pytest.fixture
def screenshots(stored: Path, tmp_path: Path) -> Path:
    directory = tmp_path / "shots"
    directory.mkdir()
    for stem in (p.stem for p in stored.glob("*.aff4l")):
        (directory / f"{stem}.png").write_bytes(PNG + stem.encode())
    return directory


def _import(
    source: Path,
    stored: Path,
    screenshots: Path,
    table: Path,
    export: Path,
    *extra: str,
) -> Result:
    return runner.invoke(
        app,
        [
            "import-manual",
            str(table),
            str(source),
            "--recipes",
            str(stored),
            "--screenshots",
            str(screenshots),
            "--format",
            "json",
            "--output",
            str(export),
            *extra,
        ],
    )


def _manifests(export: Path) -> dict[str, dict[str, Any]]:
    document = json.loads(export.read_text(encoding="utf-8"))
    return {r["run_id"]: r["manifest"] for r in document["runs"]}


def test_one_row_fills_every_run_with_identical_bytes(
    source: Path, stored: Path, screenshots: Path, tmp_path: Path
) -> None:
    table = tmp_path / "factum.csv"
    _write_table(table, stored, "factum")
    unique = _unique(stored)
    assert len(unique) < 24  # sha256 and sha512 share bytes for several mutations
    export = tmp_path / "runs.json"
    result = _import(source, stored, screenshots, table, export, "--tool-version", FACTUM_VERSION)
    assert result.exit_code == 0, result.output
    runs = _manifests(export)
    assert len(runs) == 24
    for digest, stems in unique.items():
        for stem in stems:
            manifest = runs[f"{stem}-factum-rs"]
            assert manifest["container_digest"] == digest  # byte-identical replay
            assert manifest["details"]["verdict_shown"] == (_fixture_verdict(stems[0])[0])
    m1 = runs["reference-M1-sha256-factum-rs"]
    assert (m1["manual"], m1["mode"], m1["verdict"], m1["result"]) == (
        True,
        "manual",
        "invalid",
        "detected",
    )
    assert m1["output"] == "FIXTURE failure text"
    assert runs["reference-M12-sha256-factum-rs"]["baseline_verdict"] == "valid"
    assert runs["reference-M12-sha256-factum-rs"]["result"] is None


def test_screenshot_digest_and_provenance_are_recorded(
    source: Path, stored: Path, screenshots: Path, tmp_path: Path
) -> None:
    table = tmp_path / "factum.csv"
    _write_table(table, stored, "factum")
    export = tmp_path / "runs.json"
    result = _import(source, stored, screenshots, table, export, "--tool-version", FACTUM_VERSION)
    assert result.exit_code == 0, result.output
    manifest = _manifests(export)["reference-M1-sha256-factum-rs"]
    shot = screenshots / "reference-M1-sha256.png"
    details = manifest["details"]
    assert details["evidence_sha256"] == hashlib.sha256(shot.read_bytes()).hexdigest()
    assert details["screenshot_file"] == shot.name
    assert details["recorded_by"] == "person"
    assert details["imported_from_table"] == "factum.csv"
    assert details["tool_version"] == "Factum 2.6.0"
    assert details["manual"] is True


def test_not_supported_protection_is_recorded_as_not_supported(
    source: Path, stored: Path, screenshots: Path, tmp_path: Path
) -> None:
    """Gemino's capability table has no primary-hash support: M1 is Not supported
    whatever the fixture verdict says; the verdict itself is still stored."""
    table = tmp_path / "gemino.csv"
    _write_table(
        table,
        stored,
        "gemino",
        lambda stem: ("Hash Verification Error", "FIXTURE") if "-M1-" in stem else ("Done", ""),
    )
    export = tmp_path / "runs.json"
    result = _import(source, stored, screenshots, table, export, "--tool-version", GEMINO_VERSION)
    assert result.exit_code == 0, result.output
    m1 = _manifests(export)["reference-M1-sha256-gemino"]
    assert (m1["result"], m1["support"], m1["verdict"]) == (
        "not_supported",
        "not_supported",
        "invalid",
    )


def test_export_is_readable_by_matrix_and_as_csv(
    source: Path, stored: Path, screenshots: Path, tmp_path: Path
) -> None:
    table = tmp_path / "both.csv"
    _write_table(table, stored, "factum")
    _write_table(table, stored, "gemino", lambda stem: ("Done", "FIXTURE"), append=True)
    export = tmp_path / "runs.json"
    csv_export = tmp_path / "runs.csv"
    result = _import(
        source,
        stored,
        screenshots,
        table,
        export,
        "--tool-version",
        FACTUM_VERSION,
        "--tool-version",
        GEMINO_VERSION,
        "--csv-output",
        str(csv_export),
    )
    assert result.exit_code == 0, result.output
    matrix = runner.invoke(app, ["matrix", str(export), "--signature-form", "raw"])
    assert matrix.exit_code == 0, matrix.output
    assert "factum-rs" in matrix.output and "gemino" in matrix.output
    assert "factum-rs: 1 /" in matrix.output  # M1 detected in the fixture
    rows = list(csv.DictReader(csv_export.read_text(encoding="utf-8").splitlines()))
    assert len(rows) == 48
    assert {r["manual"] for r in rows} == {"true"}


def test_missing_row_fails_and_writes_nothing(
    source: Path, stored: Path, screenshots: Path, tmp_path: Path
) -> None:
    table = tmp_path / "factum.csv"
    _write_table(table, stored, "factum", skip=lambda stem: "-M3-" in stem)
    export = tmp_path / "runs.json"
    result = _import(source, stored, screenshots, table, export, "--tool-version", FACTUM_VERSION)
    assert result.exit_code == 2
    assert "reference-M3-sha256-factum-rs: no row" in result.output
    assert not export.exists()


def test_missing_baseline_row_fails_even_when_other_rows_exist(
    source: Path, stored: Path, screenshots: Path, tmp_path: Path
) -> None:
    table = tmp_path / "factum.csv"
    _write_table(table, stored, "factum", skip=lambda stem: "-M12-" in stem)
    result = _import(
        source, stored, screenshots, table, tmp_path / "r.json", "--tool-version", FACTUM_VERSION
    )
    assert result.exit_code == 2
    assert "M12-sha256-factum-rs: no row" in result.output


def test_invalid_baseline_makes_rowless_runs_not_counted(
    source: Path, stored: Path, screenshots: Path, tmp_path: Path
) -> None:
    """ADR 0002: with a baseline that is not Valid the other runs need no row."""
    table = tmp_path / "factum.csv"
    _write_table(
        table,
        stored,
        "factum",
        lambda stem: ("\u2717 2 failures", "FIXTURE baseline fails"),
        skip=lambda stem: "-M12-" not in stem,
    )
    export = tmp_path / "runs.json"
    result = _import(source, stored, screenshots, table, export, "--tool-version", FACTUM_VERSION)
    assert result.exit_code == 0, result.output
    runs = _manifests(export)
    assert sorted(runs) == [
        "reference-M12-sha256-factum-rs",
        "reference-M12-sha512-factum-rs",
    ]
    assert {m["baseline_verdict"] for m in runs.values()} == {"invalid"}
    assert "Not run reference-M1-sha256-factum-rs" in result.output
    matrix = runner.invoke(app, ["matrix", str(export), "--signature-form", "raw"])
    assert "baseline not valid; not counted" in matrix.output


def test_a_present_row_is_recorded_even_when_the_baseline_is_invalid(
    source: Path, stored: Path, screenshots: Path, tmp_path: Path
) -> None:
    table = tmp_path / "factum.csv"
    _write_table(
        table,
        stored,
        "factum",
        lambda stem: (
            ("\u2717 2 failures", "FIXTURE") if "-M12-" in stem else ("\u2713 1 files verified", "")
        ),
    )
    export = tmp_path / "runs.json"
    result = _import(source, stored, screenshots, table, export, "--tool-version", FACTUM_VERSION)
    assert result.exit_code == 0, result.output
    assert len(_manifests(export)) == 24


def test_unreadable_verdict_is_refused_unless_the_note_states_it(
    source: Path, stored: Path, screenshots: Path, tmp_path: Path
) -> None:
    table = tmp_path / "factum.csv"
    _write_table(table, stored, "factum", lambda stem: ("something odd", "FIXTURE"))
    result = _import(
        source, stored, screenshots, table, tmp_path / "r.json", "--tool-version", FACTUM_VERSION
    )
    assert result.exit_code == 2
    assert "cannot read 'something odd' as a verdict" in result.output
    _write_table(table, stored, "factum", lambda stem: ("something odd", "FIXTURE => Valid"))
    ok = _import(
        source, stored, screenshots, table, tmp_path / "r.json", "--tool-version", FACTUM_VERSION
    )
    assert ok.exit_code == 0, ok.output
    assert {m["verdict"] for m in _manifests(tmp_path / "r.json").values()} == {"valid"}


def test_conflicting_note_and_shown_text_is_refused(
    source: Path, stored: Path, screenshots: Path, tmp_path: Path
) -> None:
    table = tmp_path / "factum.csv"
    _write_table(table, stored, "factum", lambda stem: ("\u2713 1 files verified", "=> Invalid"))
    result = _import(
        source, stored, screenshots, table, tmp_path / "r.json", "--tool-version", FACTUM_VERSION
    )
    assert result.exit_code == 2
    assert "fix the row" in result.output


def test_screenshot_and_version_problems_are_refused(
    source: Path, stored: Path, screenshots: Path, tmp_path: Path
) -> None:
    table = tmp_path / "factum.csv"
    _write_table(table, stored, "factum")
    export = tmp_path / "r.json"
    (screenshots / "reference-M1-sha256.png").unlink()
    gone = _import(source, stored, screenshots, table, export, "--tool-version", FACTUM_VERSION)
    assert gone.exit_code == 2 and "reference-M1-sha256.png" in gone.output
    (screenshots / "reference-M1-sha256.png").write_bytes(b"not an image")
    bad = _import(source, stored, screenshots, table, export, "--tool-version", FACTUM_VERSION)
    assert bad.exit_code == 2 and "not a PNG or JPEG" in bad.output
    (screenshots / "reference-M1-sha256.png").write_bytes(PNG)
    wrong = _import(
        source, stored, screenshots, table, export, "--tool-version", "factum=Factum 2.5.0"
    )
    assert wrong.exit_code == 2 and "2.6.0" in wrong.output
    absent = _import(source, stored, screenshots, table, export)
    assert absent.exit_code == 2
    assert not export.exists()


def test_a_row_for_another_container_is_reported_and_bytes_must_match(
    source: Path, stored: Path, screenshots: Path, tmp_path: Path
) -> None:
    table = tmp_path / "factum.csv"
    _write_table(table, stored, "factum")
    with table.open("a", newline="", encoding="utf-8") as handle:
        csv.writer(handle).writerow(
            ["factum", "other.aff4l", "0" * 64, "\u2713 ok", "", "reference-M1-sha256.png"]
        )
    export = tmp_path / "r.json"
    result = _import(source, stored, screenshots, table, export, "--tool-version", FACTUM_VERSION)
    assert result.exit_code == 0, result.output
    assert "matches no planned run" in result.output
