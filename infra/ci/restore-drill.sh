#!/usr/bin/env bash
# Backup and restore drill (PRD section 10): dump the migrated CI schema with
# infra/backup/backup.sh (encrypted, as the nightly workflow does), restore it
# with infra/backup/restore.sh into a database created for the drill, compare
# the row count of every table with the source, and drop the drill database
# whatever happens.
#
# Environment:
#   COVERAGE_CI_DATABASE_URL        the migrated database to dump (schema coverage)
#   COVERAGE_CI_ADMIN_DATABASE_URL  a role that may create and drop databases on
#                                   the same server (only its credentials and host
#                                   are used; the drill picks its own database name)
#   COVERAGE_PG_BIN                 optional directory with the PostgreSQL client tools

set -Eeuo pipefail

repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
source_url="${COVERAGE_CI_DATABASE_URL:?COVERAGE_CI_DATABASE_URL is required}"
admin_url="${COVERAGE_CI_ADMIN_DATABASE_URL:?COVERAGE_CI_ADMIN_DATABASE_URL is required}"
psql_bin="${COVERAGE_PG_BIN:+${COVERAGE_PG_BIN}/}psql"

libpq() { # strip a SQLAlchemy driver suffix
    if [[ "$1" =~ ^postgres(ql)?\+[A-Za-z0-9_]+:// ]]; then
        printf 'postgresql://%s' "${1#*://}"
    else
        printf '%s' "$1"
    fi
}
with_dbname() { # <url> <name>: the URL with its database name replaced
    local url="$1" base query=""
    base="${url%%\?*}"
    [[ "$url" == *\?* ]] && query="?${url#*\?}"
    printf '%s/%s%s' "${base%/*}" "$2" "$query"
}
counts() { # <url>: "schema.table rows" for every table of schema coverage, sorted
    "$psql_bin" --no-psqlrc --no-password --quiet --tuples-only --no-align --set ON_ERROR_STOP=1 \
        --dbname="$1" <<'SQL' | tr -d '\r' | sort
SELECT format('SELECT %L || %L || count(*) FROM %I.%I', schemaname || '.' || tablename, ' ', schemaname, tablename)
FROM pg_catalog.pg_tables WHERE schemaname = 'coverage' \gexec
SQL
}

source_url="$(libpq "$source_url")"
admin_url="$(libpq "$admin_url")"
work="$(mktemp -d)"
drill_db="coverage_restore_drill_$(date -u +%Y%m%d%H%M%S)_${RANDOM}"
drill_url="$(with_dbname "$admin_url" "$drill_db")"

cleanup() {
    local status=$?
    "$psql_bin" --no-psqlrc --no-password --quiet --set ON_ERROR_STOP=1 \
        --dbname="$(with_dbname "$admin_url" postgres)" --set target="$drill_db" <<'SQL' ||
SELECT format('DROP DATABASE IF EXISTS %I WITH (FORCE)', :'target') \gexec
SQL
        { printf 'drill: error: could not drop %s\n' "$drill_db" >&2; status=1; }
    printf 'drill: %s dropped\n' "$drill_db"
    rm -rf -- "$work"
    exit "$status"
}
trap cleanup EXIT

# A passphrase for this drill only, never printed.
COVERAGE_BACKUP_PASSPHRASE="$(head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')"
export COVERAGE_BACKUP_PASSPHRASE

printf 'drill: backup of the CI schema\n'
COVERAGE_BACKUP_DATABASE_URL="$source_url" bash "${repo_root}/infra/backup/backup.sh" "${work}/drill.dump.gpg"

printf 'drill: restore into %s\n' "$drill_db"
COVERAGE_RESTORE_CREATE=1 bash "${repo_root}/infra/backup/restore.sh" "${work}/drill.dump.gpg" "$drill_url"

printf 'drill: comparing row counts per table\n'
before="$(counts "$source_url")"
after="$(counts "$drill_url")"
if [[ "$before" != "$after" ]]; then
    diff <(printf '%s\n' "$before") <(printf '%s\n' "$after") >&2 || true
    printf 'drill: error: row counts differ (< source, > restored)\n' >&2
    exit 1
fi
printf 'drill: %s tables, row counts identical\n' "$(grep -c . <<<"$after")"
