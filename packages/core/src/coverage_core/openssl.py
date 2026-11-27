"""Locating the OpenSSL command line.

cryptography 50 can create detached PKCS#7 signatures but cannot verify them,
so CMS verification runs `openssl cms -verify` in a subprocess.
"""

import functools
import os
import shutil
import subprocess

from coverage_core.errors import OpenSSLUnavailable

ENVIRONMENT_VARIABLE = "COVERAGE_OPENSSL"


def openssl_binary() -> str:
    """Full path of the openssl executable: COVERAGE_OPENSSL, else the first on PATH."""
    configured = os.environ.get(ENVIRONMENT_VARIABLE)
    if configured:
        return configured
    found = shutil.which("openssl")
    if found is None:
        raise OpenSSLUnavailable(
            "the openssl command line was not found; install it or set COVERAGE_OPENSSL"
        )
    return found


@functools.cache
def openssl_version(binary: str | None = None) -> str:
    """The version line printed by `openssl version`, for run manifests."""
    executable = binary or openssl_binary()
    try:
        completed = subprocess.run(
            [executable, "version"], capture_output=True, text=True, timeout=10, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise OpenSSLUnavailable(f"cannot run {executable}: {error}") from error
    if completed.returncode != 0:
        raise OpenSSLUnavailable(f"{executable} version exited with {completed.returncode}")
    return completed.stdout.strip()
