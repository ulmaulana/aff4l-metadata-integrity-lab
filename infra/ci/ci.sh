#!/usr/bin/env bash
# Continuous integration for AFF4-L Coverage Lab (Linux). Runs every check in a
# fixed order and stops at the first failure. Called by .github/workflows/ci.yml
# and runnable on any Linux machine with uv, Node.js, pnpm, rustup and a
# PostgreSQL 17 server. No Docker: everything runs natively.
#
# Usage: bash infra/ci/ci.sh
#
# Required environment:
#   COVERAGE_TEST_DATABASE_URL      database for pytest tests marked "postgres"
#                                   (the role must be able to create schemas in it)
#   COVERAGE_CI_DATABASE_URL        database migrated with the Alembic CLI and
#                                   dumped by the restore drill; its role has the
#                                   same privileges as the lab role on Supabase
#   COVERAGE_CI_ADMIN_DATABASE_URL  a role on the same server that may create and
#                                   drop the drill database
# Optional:
#   COVERAGE_CI_PLAYWRIGHT_WITH_DEPS=1   also install the browsers' system
#                                        packages (needs sudo; CI runners)

set -Eeuo pipefail

repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
cd -- "$repo_root"
# shellcheck source=infra/ci/lib.sh
source "${repo_root}/infra/ci/lib.sh"

export CI="${CI:-true}"
summary=()
current_step=""

print_summary() {
    printf '\n== CI summary ==\n'
    local line
    for line in "${summary[@]}"; do
        printf '  %s\n' "$line"
    done
}
on_error() {
    local status=$?
    ((BASH_SUBSHELL > 0)) && exit "$status"
    printf '\nCI FAILED at step: %s\n' "$current_step" >&2
    print_summary >&2
}
trap on_error ERR

# step <name> <command...>
step() {
    current_step="$1"
    shift
    printf '\n== %s ==\n$ %s\n' "$current_step" "$*"
    local started=$SECONDS
    "$@"
    summary+=("ok  $(printf '%4ss' "$((SECONDS - started))")  ${current_step}")
}

# --- Toolchains and databases ------------------------------------------------------
[[ "$(uv --version | awk '{print $2}')" == "$COVERAGE_UV_VERSION" ]] ||
    die "uv ${COVERAGE_UV_VERSION} required, found $(uv --version)"
[[ "$(node --version)" == "v${COVERAGE_NODE_VERSION}" ]] ||
    die "Node.js ${COVERAGE_NODE_VERSION} required, found $(node --version)"
[[ "$(pnpm --version)" == "$COVERAGE_PNPM_VERSION" ]] ||
    die "pnpm ${COVERAGE_PNPM_VERSION} required, found $(pnpm --version)"
command -v rustup >/dev/null 2>&1 || die "rustup is required (the aff4-forensic harness is built here)"
for variable in COVERAGE_TEST_DATABASE_URL COVERAGE_CI_DATABASE_URL COVERAGE_CI_ADMIN_DATABASE_URL; do
    [[ -n "${!variable:-}" ]] || die "${variable} must be set; database steps are never skipped in CI"
done

# --- Python -------------------------------------------------------------------------
step "uv sync" uv sync --all-packages --locked
step "ruff check" uv run --locked ruff check .
step "ruff format" uv run --locked ruff format --check .
step "mypy" uv run --locked mypy .
step "pytest" uv run --locked pytest
# The Alembic CLI exactly as developers and deployments run it, against a role
# with the lab role's Supabase privileges (owns schema coverage, nothing else).
step "alembic upgrade head" env COVERAGE_DATABASE_URL="$COVERAGE_CI_DATABASE_URL" \
    COVERAGE_ADMIN_DATABASE_URL="$COVERAGE_CI_DATABASE_URL" \
    uv run --locked --package coverage-db alembic upgrade head
step "backup and restore drill" bash infra/ci/restore-drill.sh

# --- JavaScript ------------------------------------------------------------------------
step "pnpm install" pnpm install --frozen-lockfile --ignore-scripts
# No package code runs before this check.
step "npm denylist" pnpm deps:check
step "vercel.json headers" node infra/vercel/vercel-config.mjs --check-committed
step "prettier" pnpm format:check
step "DESIGN.md lint" pnpm design:lint
step "theme check" pnpm --filter web theme:check
step "eslint" pnpm -r lint
step "typecheck" pnpm -r typecheck
step "web unit tests" pnpm --filter web test
step "web build" pnpm --filter web build
playwright_args=(install)
if [[ "${COVERAGE_CI_PLAYWRIGHT_WITH_DEPS:-0}" == "1" ]]; then
    playwright_args+=(--with-deps)
fi
step "playwright browsers" pnpm --filter web exec playwright "${playwright_args[@]}"
step "web e2e" pnpm --filter web e2e

# --- Dependency vulnerability audits ------------------------------------------------------
step "dependency audits" bash infra/ci/audit.sh

# --- aff4-forensic harness ------------------------------------------------------------------
harness="${repo_root}/tools/aff4-forensic-harness"
channel="$(toolchain_channel "${harness}/rust-toolchain.toml")"
[[ -n "$channel" ]] || die "no channel in ${harness}/rust-toolchain.toml"
step "rust toolchain ${channel}" rustup toolchain install "$channel" --profile minimal
# Run inside the harness directory: rustup reads rust-toolchain.toml from the
# working directory, not from --manifest-path.
step "cargo build" env -C "$harness" cargo build --locked --release
step "cargo test" env -C "$harness" cargo test --locked
step "harness smoke test (coverage-lab --verifier aff4-forensic)" \
    bash infra/ci/harness-smoke.sh "${harness}/target/release/aff4-forensic-harness"

trap - ERR
print_summary
printf '\nCI passed\n'
