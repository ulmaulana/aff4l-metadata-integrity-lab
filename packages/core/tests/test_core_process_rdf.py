import sys
from pathlib import Path

import pytest

from coverage_core.errors import OpenSSLUnavailable, TurtleSyntaxError
from coverage_core.limits import MAX_CAPTURED_OUTPUT
from coverage_core.openssl import ENVIRONMENT_VARIABLE, openssl_binary, openssl_version
from coverage_core.process import (
    WORKDIR_PLACEHOLDER,
    fresh_workdir,
    minimal_environment,
    run_process,
)
from coverage_core.rdf import (
    imports,
    member_for_resource,
    parse_graph,
    primary_subject,
    recorded_digests,
    resource_for_member,
    volume_arn,
)
from coverage_core.spec import HashAlgorithm, is_turtle_store_name
from coverage_core.zipio import Container, Member


def test_run_process_captures_output_and_exit_code() -> None:
    with fresh_workdir() as workdir:
        record = run_process(
            [sys.executable, "-c", "import sys; print('out'); sys.exit(3)"], workdir=workdir
        )
    assert record.exit_code == 3
    assert record.output.strip() == "out"
    assert not record.timed_out
    assert not record.sandboxed


def test_run_process_truncates_output() -> None:
    script = f"import sys; sys.stdout.write('x' * {MAX_CAPTURED_OUTPUT * 2})"
    with fresh_workdir() as workdir:
        record = run_process([sys.executable, "-c", script], workdir=workdir)
    assert record.output_truncated
    assert len(record.output) == MAX_CAPTURED_OUTPUT


def test_run_process_times_out() -> None:
    with fresh_workdir() as workdir:
        record = run_process(
            [sys.executable, "-c", "import time; time.sleep(30)"], workdir=workdir, timeout=0.5
        )
    assert record.timed_out
    assert record.exit_code is None


def test_run_process_closes_stdin_and_redacts_workdir() -> None:
    with fresh_workdir() as workdir:
        record = run_process(
            [sys.executable, "-c", "import sys; print(repr(sys.stdin.read()))", str(workdir)],
            workdir=workdir,
        )
    assert "''" in record.output
    assert record.argv[-1] == WORKDIR_PLACEHOLDER


def test_fresh_workdir_is_removed() -> None:
    with fresh_workdir() as workdir:
        (workdir / "file").write_text("x")
        kept = Path(workdir)
    assert not kept.exists()


def test_minimal_environment_is_minimal(tmp_path: Path) -> None:
    env = minimal_environment(tmp_path, {"EXTRA": "1"})
    assert env["TMP"] == str(tmp_path)
    assert env["EXTRA"] == "1"
    assert "COVERAGE_DATABASE_URL" not in env


def test_openssl_binary_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENVIRONMENT_VARIABLE, "C:/custom/openssl.exe")
    assert openssl_binary() == "C:/custom/openssl.exe"
    monkeypatch.delenv(ENVIRONMENT_VARIABLE)
    monkeypatch.setenv("PATH", "")
    with pytest.raises(OpenSSLUnavailable):
        openssl_binary()


def test_openssl_version_of_a_missing_binary() -> None:
    with pytest.raises(OpenSSLUnavailable):
        openssl_version("definitely-not-openssl-binary")


@pytest.mark.openssl
def test_openssl_version_line() -> None:
    assert openssl_version().startswith("OpenSSL")


VOLUME = "aff4://3f6d8397-002b-4bd4-8fb9-e961f1a21e18"
PRIMARY = f"""@prefix aff4: <http://aff4.org/Schema#> .
@prefix aff4l: <https://aff4.org/Schema/2022/#> .
<{VOLUME}> a aff4:ZipVolume ; aff4l:imports <{VOLUME}/information.turtle.2> .
<{VOLUME}/information.turtle.2> aff4:hash "AB"^^aff4:SHA256 , "cd"^^aff4:SHA3-256 .
""".encode()


def test_graph_helpers() -> None:
    graph = parse_graph(PRIMARY)
    container = Container.of([Member("information.turtle", PRIMARY)])
    assert volume_arn(container, graph) == VOLUME
    assert imports(graph) == [f"{VOLUME}/information.turtle.2"]
    digests = recorded_digests(graph, f"{VOLUME}/information.turtle.2")
    assert [(d.algorithm, d.value) for d in digests] == [
        (HashAlgorithm.SHA256, "ab"),
        (None, "cd"),
    ]
    assert member_for_resource(VOLUME, f"{VOLUME}/information.turtle.2") == "information.turtle.2"
    assert member_for_resource(VOLUME, "aff4://elsewhere/x") is None
    assert member_for_resource(None, f"{VOLUME}/x") is None
    assert resource_for_member(VOLUME, "x") == f"{VOLUME}/x"
    assert primary_subject(VOLUME) == f"{VOLUME}/information.turtle"


def test_volume_from_description() -> None:
    container = Container.of([Member("container.description", f"{VOLUME}\n".encode())])
    assert volume_arn(container, None) == VOLUME
    assert volume_arn(Container.of([]), None) is None


def test_parse_graph_errors() -> None:
    with pytest.raises(TurtleSyntaxError):
        parse_graph(b"<unterminated")
    with pytest.raises(TurtleSyntaxError):
        parse_graph(b"\xff")


def test_turtle_store_names() -> None:
    assert is_turtle_store_name("information.turtle")
    assert is_turtle_store_name("information.turtle.2")
    assert is_turtle_store_name("information.turtle.hashes")
    assert not is_turtle_store_name("information.turtle.sig")
    assert not is_turtle_store_name("information.turtle.name1.cer")
    assert not is_turtle_store_name("version.txt")
