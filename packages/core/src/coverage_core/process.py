"""Running verifier subprocesses.

Every subprocess gets an argument list (never a shell), a timeout, a minimal
environment and a fresh temporary directory that is removed afterwards. Network
isolation and the non-root user are provided by the sandbox prefix that the
worker configures on Linux (docs/adr/0004-verifier-sandbox.md).
"""

import contextlib
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from coverage_core.limits import MAX_CAPTURED_OUTPUT, VERIFIER_TIMEOUT_SECONDS

WORKDIR_PLACEHOLDER = "$WORKDIR"

_WINDOWS_ENV = ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT")


@dataclass(frozen=True, slots=True)
class CommandRecord:
    """What one subprocess did, as stored in a run manifest."""

    argv: tuple[str, ...]
    exit_code: int | None
    output: str
    output_truncated: bool
    duration_ms: int
    timed_out: bool
    sandboxed: bool


@contextlib.contextmanager
def fresh_workdir(parent: Path | None = None) -> Iterator[Path]:
    """A new empty directory, removed with everything in it on exit."""
    path = Path(tempfile.mkdtemp(prefix="coverage-run-", dir=parent))
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


def minimal_environment(workdir: Path, extra: Mapping[str, str] | None = None) -> dict[str, str]:
    env = {"PATH": os.environ.get("PATH", "")}
    if sys.platform == "win32":
        env.update({name: os.environ[name] for name in _WINDOWS_ENV if name in os.environ})
    else:
        env["LANG"] = "C.UTF-8"
        env["LC_ALL"] = "C.UTF-8"
    for name in ("HOME", "TMP", "TEMP", "TMPDIR", "USERPROFILE"):
        env[name] = str(workdir)
    if extra:
        env.update(extra)
    return env


class _BoundedReader(threading.Thread):
    """Reads a pipe to the end, keeping only the first `limit` bytes."""

    def __init__(self, stream: IO[bytes], limit: int) -> None:
        super().__init__(daemon=True)
        self.stream = stream
        self.limit = limit
        self.kept = bytearray()
        self.dropped = 0

    def run(self) -> None:
        while chunk := self.stream.read(8192):
            room = self.limit - len(self.kept)
            if room > 0:
                self.kept.extend(chunk[:room])
            self.dropped += max(0, len(chunk) - max(room, 0))


def run_process(
    argv: Sequence[str],
    *,
    workdir: Path,
    timeout: float = VERIFIER_TIMEOUT_SECONDS,
    extra_env: Mapping[str, str] | None = None,
    sandbox_prefix: Sequence[str] = (),
) -> CommandRecord:
    """Run argv in workdir and capture its combined output, truncated at 64 KiB.

    stdin is closed. On POSIX the child gets its own session so a timeout
    kills the whole process group.
    """
    command = [*sandbox_prefix, *argv]
    started = time.monotonic()
    process = subprocess.Popen(
        command,
        cwd=workdir,
        env=minimal_environment(workdir, extra_env),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        shell=False,
        start_new_session=sys.platform != "win32",
    )
    if process.stdout is None:
        raise RuntimeError("the subprocess has no output pipe")
    reader = _BoundedReader(process.stdout, MAX_CAPTURED_OUTPUT)
    reader.start()
    timed_out = False
    try:
        exit_code: int | None = process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        _kill(process)
        process.wait()
        exit_code = None
    reader.join(timeout=5)
    duration_ms = int((time.monotonic() - started) * 1000)
    # Replacement characters can make decoded text longer than the raw bytes.
    output, cut = truncate_text(bytes(reader.kept).decode("utf-8", errors="replace"))
    return CommandRecord(
        argv=tuple(_redact_workdir(part, workdir) for part in argv),
        exit_code=exit_code,
        output=output,
        output_truncated=reader.dropped > 0 or cut,
        duration_ms=duration_ms,
        timed_out=timed_out,
        sandboxed=bool(sandbox_prefix),
    )


def _kill(process: subprocess.Popen[bytes]) -> None:
    if sys.platform != "win32":
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)
    with contextlib.suppress(ProcessLookupError):
        process.kill()


def truncate_text(text: str) -> tuple[str, bool]:
    """Keep at most 64 KiB of UTF-8; True when something was cut."""
    encoded = text.encode("utf-8")
    if len(encoded) <= MAX_CAPTURED_OUTPUT:
        return text, False
    return encoded[:MAX_CAPTURED_OUTPUT].decode("utf-8", errors="ignore"), True


def _redact_workdir(part: str, workdir: Path) -> str:
    return part.replace(str(workdir), WORKDIR_PLACEHOLDER)
