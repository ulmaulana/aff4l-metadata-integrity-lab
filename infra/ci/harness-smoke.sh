#!/usr/bin/env bash
# Smoke test of the aff4-forensic harness through the CLI (ADR 0006: the
# aff4-forensic column is filled by CLI runs on Linux, imported into run sets).
#
# Builds a container with the bundled samples (fixture data), runs the baseline
# M12 and the mutation M1 with `coverage-lab run --verifier aff4-forensic`, and
# prints what the verifier recorded for each run. Fails when the CLI fails or
# when the harness is not usable: missing, crashed, timed out, exit codes other
# than 0 (verification ran) and 3 (the library returned an error), or output
# that breaks the harness contract. A verdict of "error" with exit code 3 is a
# measurement, not a failure: from its source the library cannot open AFF4-L
# logical containers (docs/verifiers/aff4-forensic-0.1.2.md), and the run must
# record exactly that.
#
# Usage: harness-smoke.sh <harness-binary>

set -Eeuo pipefail

(($# == 1)) || { printf 'usage: %s <harness-binary>\n' "$(basename -- "$0")" >&2; exit 2; }
harness="$(cd -- "$(dirname -- "$1")" && pwd)/$(basename -- "$1")"
[[ -x "$harness" ]] || { printf 'harness-smoke: %s is not an executable file\n' "$harness" >&2; exit 2; }
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."

work="$(mktemp -d)"
trap 'rm -rf -- "$work"' EXIT

printf '== build a fixture container ==\n'
uv run --locked --package coverage-cli coverage-lab build "${work}/smoke.aff4l" --format json

printf '== coverage-lab run --verifier aff4-forensic (M12, M1) ==\n'
COVERAGE_AFF4_FORENSIC_HARNESS="$harness" uv run --locked --package coverage-cli coverage-lab run "${work}/smoke.aff4l" \
    --verifier aff4-forensic --mutation M12 --mutation M1 --hash sha256 \
    --format json --output "${work}/runs.json"

printf '== recorded results ==\n'
uv run --locked --package coverage-cli python - "${work}/runs.json" <<'PY'
import json
import sys
from pathlib import Path

CONTRACT_KEYS = {"harness_version", "library", "library_version", "verdict", "checks", "error"}


def harness_problem(manifest: dict) -> str | None:
    """Why the harness is not usable, or None when it behaved per its contract."""
    commands = manifest["commands"]
    if len(commands) != 1:
        return f"expected one harness command, found {len(commands)}"
    command = commands[0]
    if command["timed_out"]:
        return "the harness timed out"
    if command["exit_code"] not in (0, 3):
        return f"the harness exited with {command['exit_code']}"
    lines = [line for line in command["output"].splitlines() if line.strip()]
    if not lines or (command["exit_code"] == 0 and len(lines) != 1):
        return f"the harness printed {len(lines)} lines instead of one JSON object"
    try:
        # On exit 3 diagnostics may precede the JSON object on the last line.
        report = json.loads(lines[-1])
    except json.JSONDecodeError as error:
        return f"the harness output is not JSON: {error}"
    if not isinstance(report, dict) or set(report) != CONTRACT_KEYS:
        return "the harness output does not have the contract's keys"
    if report["library"] != "aff4-forensic" or report["verdict"] not in ("valid", "invalid", "error"):
        return "the harness output does not match the contract's values"
    return None


document = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
runs = document["runs"]
problems = 0
for entry in runs:
    m = entry["manifest"]
    print(
        f"{m['mutation']:>4}  verifier={m['verifier']} {m['verifier_version']}  "
        f"verdict={m['verdict']}  result={m['result']}  "
        f"baseline={m['baseline_verdict']}  exit_code={m['exit_code']}  "
        f"sandboxed={m['sandboxed']}  duration_ms={m['duration_ms']}"
    )
    if m.get("error"):
        print(f"      error: {m['error']}")
    print("      output: " + (m["output"][:400].replace("\n", " | ") or "(empty)"))
    problem = harness_problem(m)
    if problem is not None:
        print(f"      harness not usable: {problem}", file=sys.stderr)
        problems += 1
if not runs:
    print("no runs were recorded", file=sys.stderr)
    sys.exit(1)
if problems:
    print(f"{problems} of {len(runs)} runs show an unusable harness", file=sys.stderr)
    sys.exit(1)
print(f"{len(runs)} runs recorded; the harness followed its contract in every run")
PY
