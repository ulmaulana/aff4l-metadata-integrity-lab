#!/usr/bin/env bash
# Dependency vulnerability audits (PRD section 8: CI fails on known
# vulnerabilities). Run by infra/ci/ci.sh on every push and by the weekly
# scheduled job in .github/workflows/ci.yml, so a vulnerability published after
# the last push is still caught.
#
# Both audits read the lockfiles only; no package code runs.

set -Eeuo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."

printf '== pnpm audit (production dependencies) ==\n'
pnpm audit --prod

# uv 0.11.21 marks "uv audit" as experimental; the flag acknowledges that.
printf '== uv audit (all locked Python packages) ==\n'
uv audit --preview-features audit-command --locked
