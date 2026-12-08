"""gemino-harness: runs the three routines Gemino 2.11.0 runs for
"Tools -> Verify AFF4-L Container" on one container, without the GUI, and
prints exactly one JSON object on stdout.

Usage: python -I gemino_harness.py <container-path>
Environment: GEMINO_SRC is the directory `src/main/python` of an unmodified
checkout of Gemino at tag v2.11.0 (it holds the `gemino` package).

Exit codes: 0 the routines ran (verdict valid or invalid), 2 usage error or
unreadable input path or wrong Gemino version, 3 a routine raised.

What is run, in the order the GUI runs it (gemino/widgets/main/main_window.py,
`MainWindow.verify_aff4`, lines 121-175; gemino/widgets/common/progress_window.py,
lines 151-154):

1. `gemino.threads.aff4.utils.number_of_items(path)`;
2. `GetSummaryThread(path).run()`, the body of the thread that parses the
   container and counts its images; its result (file count, total size) is
   what the GUI passes on;
3. `VerifyThread(path, total_files, total_size).run()`, the body of the thread
   that verifies the container; `run` calls `verify_aff4`.

The routines are called unmodified, with a signal sink in place of the progress
window. The harness adds no check, skips none and never turns an exception into
a verdict: the verdict is the final status the GUI shows ("done" is valid,
"error_hash" is invalid); an exception in any routine is "error", which is what
the examiner sees when the GUI stops at "Unable to Verify" or never finishes.
The Qt event loop is not used: `run()` is executed on the calling thread, and
the signals have direct connections to the sink. Everything the routines print
is captured and reported, never lost and never mixed into stdout.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import traceback
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

HARNESS_VERSION = "0.1.0"
LIBRARY = "gemino"
LIBRARY_VERSION = "2.11.0"

EXIT_RAN = 0
EXIT_USAGE_OR_IO = 2
EXIT_LIBRARY_ERROR = 3

USAGE = "usage: python -I gemino_harness.py <container-path>"
# One captured text field is cut here, with a marker that says how much was cut.
MAX_TEXT_CHARS = 16_000

VERDICT_BY_STATUS = {"done": "valid", "error_hash": "invalid"}


def clip(text: str) -> str:
    """The text, or its first MAX_TEXT_CHARS characters and a marker with the rest's size."""
    if len(text) <= MAX_TEXT_CHARS:
        return text
    return f"{text[:MAX_TEXT_CHARS]}\n[clipped {len(text) - MAX_TEXT_CHARS} more characters]"


def check(name: str, outcome: str, detail: str) -> dict[str, str]:
    return {"name": name, "outcome": outcome, "detail": clip(detail)}


def report(verdict: str, checks: Sequence[dict[str, str]], error: str | None) -> dict[str, Any]:
    """One harness object: the same six keys as tools/aff4-forensic-harness."""
    return {
        "harness_version": HARNESS_VERSION,
        "library": LIBRARY,
        "library_version": LIBRARY_VERSION,
        "verdict": verdict,
        "checks": list(checks),
        "error": error,
    }


def exit_code_for(result: dict[str, Any]) -> int:
    return EXIT_RAN if result["verdict"] in ("valid", "invalid") else EXIT_LIBRARY_ERROR


def usage_error(message: str) -> dict[str, Any]:
    return report("error", [], message)


def verdict_for_status(status: object) -> str | None:
    """valid for "done", invalid for "error_hash", None for any other status."""
    return VERDICT_BY_STATUS.get(status) if isinstance(status, str) else None


def final_progress(emitted: Sequence[Any], src: str) -> dict[str, Any] | None:
    """The last progress entry for `src` that carries a status, as the GUI keeps it.

    `emitted` holds the `ProgressData` objects (status, payload) the thread sent;
    the GUI's progress window overwrites the volume's state with each one that has
    an entry for the volume (progress_window.py `update_progress`).
    """
    last: dict[str, Any] | None = None
    for item in emitted:
        payload = getattr(item, "payload", None)
        if isinstance(payload, dict) and isinstance(payload.get(src), dict):
            entry = payload[src]
            if "status" in entry:
                last = entry
    return last


class Capture:
    """Redirects file descriptors 1 and 2 to a temporary file while active.

    Qt, pyaff4 and the routines print to both; stdout must stay one JSON line.
    """

    def __init__(self) -> None:
        self._file = tempfile.TemporaryFile(mode="w+b")
        self._saved: list[tuple[int, int]] = []

    def __enter__(self) -> Capture:
        sys.stdout.flush()
        sys.stderr.flush()
        for fd in (1, 2):
            self._saved.append((fd, os.dup(fd)))
            os.dup2(self._file.fileno(), fd)
        return self

    def __exit__(self, *exc: object) -> None:
        sys.stdout.flush()
        sys.stderr.flush()
        for fd, saved in self._saved:
            os.dup2(saved, fd)
            os.close(saved)

    def text(self) -> str:
        self._file.seek(0)
        return self._file.read().decode("utf-8", errors="replace")


def environment_detail(gemino_vars_version: str) -> str:
    from importlib import metadata

    def version(name: str) -> str:
        try:
            return metadata.version(name)
        except metadata.PackageNotFoundError:
            return "not installed"

    return (
        f"gemino {gemino_vars_version}; pyaff4 {version('pyaff4')}; "
        f"PySide6 {version('PySide6')}; python {sys.version.split()[0]}"
    )


def run_routines(
    src: str, gemino_src: Path, emit_checks: Callable[[dict[str, str]], None]
) -> tuple[str, str | None]:
    """Run the GUI's routines; returns (verdict, error). Raises nothing but BaseException."""
    sys.path.insert(0, str(gemino_src))
    from PySide6.QtCore import QCoreApplication, Qt

    from gemino.threads.aff4.get_summary import GetSummaryThread
    from gemino.threads.aff4.utils import number_of_items
    from gemino.threads.copy.logical.copy import VerifyThread
    from gemino.vars import VERSION

    if VERSION != LIBRARY_VERSION:
        return "error", f"gemino/vars.py says {VERSION}, this harness measures {LIBRARY_VERSION}"
    # Signals and QThread objects need a core application; no GUI is created.
    _app = QCoreApplication.instance() or QCoreApplication([])
    emit_checks(check("environment", "recorded", environment_detail(VERSION)))

    try:
        items = number_of_items(src)
    except Exception:
        emit_checks(check("number_of_items", "exception", traceback.format_exc()))
        return "error", "number_of_items raised (the GUI shows Unable to Verify)"
    emit_checks(check("number_of_items", "completed", f"{items} ZIP members"))

    summary: list[Any] = []
    summary_thread = GetSummaryThread(src)
    summary_thread.task_progress.connect(summary.append, Qt.ConnectionType.DirectConnection)
    try:
        summary_thread.run()
    except Exception:
        emit_checks(check("GetSummaryThread", "exception", traceback.format_exc()))
        return "error", "GetSummaryThread raised (the GUI never reaches the verification)"
    done = [item for item in summary if getattr(item, "status", None) == 0]
    if len(done) != 1:
        emit_checks(check("GetSummaryThread", "no_result", f"{len(done)} completion signals"))
        return "error", "GetSummaryThread sent no completion signal"
    total_files = done[0].payload["total_files"]
    total_size = done[0].payload["total_size"]
    emit_checks(check("GetSummaryThread", "completed", f"{total_files} images, {total_size} bytes"))

    emitted: list[Any] = []
    verify_thread = VerifyThread(src, total_files, total_size)
    verify_thread.verify_progress.connect(emitted.append, Qt.ConnectionType.DirectConnection)
    try:
        verify_thread.run()
    except Exception:
        emit_checks(check("VerifyThread", "exception", traceback.format_exc()))
        return "error", "VerifyThread raised (the GUI never finishes)"
    entry = final_progress(emitted, src)
    if entry is None:
        emit_checks(check("VerifyThread", "no_status", f"{len(emitted)} progress signals"))
        return "error", "VerifyThread sent no status for the container"
    status = entry["status"]
    emit_checks(
        check(
            "VerifyThread",
            str(status),
            f"{entry.get('processed_files')} files, {entry.get('processed_bytes')} bytes; "
            f"{entry.get('current_file', '')}",
        )
    )
    emit_checks(check("verification_log", "recorded", str(entry.get("log", ""))))
    verdict = verdict_for_status(status)
    if verdict is None:
        return "error", f"VerifyThread ended with the status {status!r}"
    return verdict, None


def run(args: Sequence[str], environ: dict[str, str]) -> dict[str, Any]:
    if len(args) != 1:
        return usage_error(f"expected exactly one argument, got {len(args)}; {USAGE}")
    path = Path(args[0])
    if not path.is_file():
        return usage_error(f"cannot read {path}: not a regular file")
    try:
        with path.open("rb"):
            pass
    except OSError as error:
        return usage_error(f"cannot open {path}: {error}")
    configured = environ.get("GEMINO_SRC")
    if not configured or not (Path(configured) / "gemino" / "vars.py").is_file():
        return usage_error("GEMINO_SRC must name Gemino's src/main/python directory")

    checks: list[dict[str, str]] = []
    capture = Capture()
    try:
        with capture:
            verdict, error = run_routines(str(path), Path(configured), checks.append)
    except Exception:
        checks.append(check("harness", "exception", traceback.format_exc()))
        verdict, error = "error", "the harness could not run the routines"
    printed = capture.text()
    if printed.strip():
        checks.append(check("captured_output", "recorded", printed))
    return report(verdict, checks, error)


def main() -> int:
    result = run(sys.argv[1:], dict(os.environ))
    code = exit_code_for(result)
    if code == EXIT_LIBRARY_ERROR and not result["checks"]:
        code = EXIT_USAGE_OR_IO
    if code == EXIT_USAGE_OR_IO:
        print(USAGE, file=sys.stderr)
    print(json.dumps(result, ensure_ascii=True))
    return code


if __name__ == "__main__":
    sys.exit(main())
