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

install_pgdg_packages postgresql-17 postgresql-client-17
sudo systemctl start postgresql@17-main.service
# The runner image may already hold a PostgreSQL 16 cluster on 5432; use the
# port the 17/main cluster was given.
port="$(pg_lsclusters --no-header | awk '$1 == "17" && $2 == "main" {print $3}')"
[[ -n "$port" ]] || die "no PostgreSQL 17 cluster found"

secret() { openssl rand -hex 24; }
test_password="$(secret)"
app_password="$(secret)"
admin_password="$(secret)"
for value in "$test_password" "$app_password" "$admin_password"; do
    printf '::add-mask::%s\n' "$value"
done

as_postgres() { sudo -u postgres psql --port "$port" --no-psqlrc --quiet --set ON_ERROR_STOP=1 "$@"; }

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
as_postgres --dbname=coverage_ci --file="${repo_root}/infra/supabase/01-role.sql"
as_postgres --dbname=coverage_ci --file="${repo_root}/infra/supabase/02-schema.sql"
as_postgres --dbname=postgres <<SQL
ALTER ROLE coverage_app PASSWORD '${app_password}';
SQL

base="127.0.0.1:${port}"
{
    printf 'COVERAGE_TEST_DATABASE_URL=postgresql+psycopg://coverage:%s@%s/coverage_test\n' "$test_password" "$base"
    printf 'COVERAGE_CI_DATABASE_URL=postgresql+psycopg://coverage_app:%s@%s/coverage_ci\n' "$app_password" "$base"
    printf 'COVERAGE_CI_ADMIN_DATABASE_URL=postgresql://postgres:%s@%s/postgres\n' "$admin_password" "$base"
    printf 'COVERAGE_PG_BIN=/usr/lib/postgresql/17/bin\n'
} >>"$GITHUB_ENV"
printf 'CI databases ready on port %s\n' "$port"
