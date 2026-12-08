#!/usr/bin/env bash
# Install PostgreSQL 17 on the CI runner (ubuntu-24.04) from the PGDG apt
# repository and create the CI databases. Natively, with systemctl: no service
# containers, no Docker. Writes the connection URLs to $GITHUB_ENV.
#
#   coverage_test  pytest (tests marked "postgres"); owned by role `coverage`,
#                  which creates one schema per test session
#   coverage_ci    the Alembic CLI and the restore drill; prepared with the same
#                  infra/supabase/01-role.sql and 02-schema.sql the owner runs on
#                  Supabase, so `coverage_app` has exactly the lab role's
#                  privileges there (owns schema coverage, no CREATE on the database)
#   postgres       superuser over TCP, only for creating and dropping the drill
#                  database
#
# Passwords are random per run and masked in the job log.

set -Eeuo pipefail

repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
# shellcheck source=infra/ci/lib.sh
source "${repo_root}/infra/ci/lib.sh"
[[ -n "${GITHUB_ENV:-}" ]] || die "run inside GitHub Actions (GITHUB_ENV is not set)"

# The runner image ships PostgreSQL 16 with its 16/main cluster (port 5432,
# service disabled). postgresql-common creates a main cluster on install only
# when no cluster of any version exists, so installing postgresql-17 creates
# no 17/main cluster and postgresql@17-main.service has no configuration to
# start from. Create the cluster explicitly, on a port of its own so that the
# preinstalled cluster can never collide with it; an existing 17/main cluster
# is used on whatever port it has.
pg_version=17
pg_cluster=main
port=5433
pg_bin="/usr/lib/postgresql/${pg_version}/bin"
unit="postgresql@${pg_version}-${pg_cluster}.service"

diagnose() {
    printf '\n--- PostgreSQL diagnostics ---\n' >&2
    pg_lsclusters >&2 || true
    sudo systemctl status "$unit" --no-pager >&2 || true
    sudo journalctl -u "$unit" --no-pager -n 100 >&2 || true
    sudo tail -n 50 "/var/log/postgresql/postgresql-${pg_version}-${pg_cluster}.log" >&2 || true
    sudo ss -ltnp 2>/dev/null | grep -E ':(5432|'"${port}"')' >&2 || true
}
trap 'status=$?; ((status == 0)) || diagnose' EXIT

install_pgdg_packages "postgresql-${pg_version}" "postgresql-client-${pg_version}"
printf 'Clusters after installing the packages:\n'
pg_lsclusters || true

if ! pg_lsclusters --no-header | awk -v v="$pg_version" -v c="$pg_cluster" '$1 == v && $2 == c {found = 1} END {exit !found}'; then
    sudo pg_createcluster "$pg_version" "$pg_cluster" --port "$port" --start-conf auto -- \
        --auth-local=peer --auth-host=scram-sha-256
    sudo systemctl daemon-reload
fi
port="$(pg_lsclusters --no-header | awk -v v="$pg_version" -v c="$pg_cluster" '$1 == v && $2 == c {print $3}')"
[[ "$port" =~ ^[0-9]+$ ]] || die "no PostgreSQL ${pg_version}/${pg_cluster} cluster found"

sudo systemctl start "$unit"
ready=0
for _ in $(seq 1 30); do
    if "${pg_bin}/pg_isready" --host 127.0.0.1 --port "$port" --quiet; then
        ready=1
        break
    fi
    sleep 1
done
((ready == 1)) || die "PostgreSQL ${pg_version} is not accepting connections on 127.0.0.1:${port} after 30 s"

secret() { openssl rand -hex 24; }
test_password="$(secret)"
app_password="$(secret)"
admin_password="$(secret)"
for value in "$test_password" "$app_password" "$admin_password"; do
    printf '::add-mask::%s\n' "$value"
done

as_postgres() { sudo -u postgres "${pg_bin}/psql" --port "$port" --no-psqlrc --quiet --set ON_ERROR_STOP=1 "$@"; }

as_postgres --dbname=postgres <<SQL
CREATE ROLE coverage LOGIN PASSWORD '${test_password}';
CREATE DATABASE coverage_test OWNER coverage TEMPLATE template0 ENCODING 'UTF8';
CREATE DATABASE coverage_ci TEMPLATE template0 ENCODING 'UTF8';
-- The roles Supabase's Data API uses, so the Supabase scripts run unchanged.
CREATE ROLE anon NOLOGIN;
CREATE ROLE authenticated NOLOGIN;
CREATE ROLE service_role NOLOGIN;
ALTER ROLE postgres PASSWORD '${admin_password}';
SQL
# Fed on standard input, opened by the runner user: the postgres user may not
# be allowed into the runner's home directory.
as_postgres --dbname=coverage_ci <"${repo_root}/infra/supabase/01-role.sql"
as_postgres --dbname=coverage_ci <"${repo_root}/infra/supabase/02-schema.sql"
as_postgres --dbname=postgres <<SQL
ALTER ROLE coverage_app PASSWORD '${app_password}';
SQL

base="127.0.0.1:${port}"
{
    printf 'COVERAGE_TEST_DATABASE_URL=postgresql+psycopg://coverage:%s@%s/coverage_test\n' "$test_password" "$base"
    printf 'COVERAGE_CI_DATABASE_URL=postgresql+psycopg://coverage_app:%s@%s/coverage_ci\n' "$app_password" "$base"
    printf 'COVERAGE_CI_ADMIN_DATABASE_URL=postgresql://postgres:%s@%s/postgres\n' "$admin_password" "$base"
    printf 'COVERAGE_PG_BIN=%s\n' "$pg_bin"
} >>"$GITHUB_ENV"
trap - EXIT
printf 'CI databases ready on port %s\n' "$port"
