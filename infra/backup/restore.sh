#!/usr/bin/env bash
# Restore a lab archive made by backup.sh, then check it.
#
# Usage: restore.sh <archive> <target-database-url>
#
#   <archive>              a .dump file, or a .gpg file (needs COVERAGE_BACKUP_PASSPHRASE)
#   <target-database-url>  libpq URL of the database to restore into
#
# Two modes:
#   COVERAGE_RESTORE_CREATE=1  the target database must not exist yet; it is
#                              created on the same server (through the
#                              `postgres` maintenance database) and dropped
#                              again if anything fails. Used by the CI drill
#                              and for local restores.
#   (default)                  the target database exists (for example a new
#                              Supabase project) and must not contain any
#                              schema the archive creates. Nothing in it is
#                              changed or dropped.
#
# The restore runs in one transaction with --exit-on-error, so a failed
# restore leaves nothing behind. The check then compares the archive's table
# list with the tables in the restored schemas, one by one, and prints the
# Alembic revision and row counts (counts only, never row data).
#
# Other environment:
#   COVERAGE_BACKUP_PASSPHRASE  passphrase of a .gpg archive (read from a pipe, never echoed)
#   COVERAGE_PG_BIN             directory with psql and pg_restore (default: PATH)

set -Eeuo pipefail
umask 077

say() { printf 'restore: %s\n' "$*"; }
fail() {
    printf 'restore: error: %s\n' "$*" >&2
    exit 1
}

if (($# != 2)); then
    printf 'usage: %s <archive> <target-database-url>\n' "$(basename -- "$0")" >&2
    exit 2
fi
archive="$1"
target_url="$2"
create="${COVERAGE_RESTORE_CREATE:-0}"
passphrase="${COVERAGE_BACKUP_PASSPHRASE:-}"
pg_bin="${COVERAGE_PG_BIN:-}"

tool() {
    if [[ -n "$pg_bin" ]]; then
        printf '%s/%s' "$pg_bin" "$1"
    else
        command -v "$1" || printf '%s' "$1"
    fi
}
psql_bin="$(tool psql)"
pg_restore_bin="$(tool pg_restore)"

# libpq URL handling: strip a SQLAlchemy driver suffix, split off the query
# string, and replace the database name (the last path segment).
normalize_url() {
    local url="$1"
    if [[ "$url" =~ ^postgres(ql)?\+[A-Za-z0-9_]+:// ]]; then
        url="postgresql://${url#*://}"
    fi
    [[ "$url" =~ ^postgres(ql)?://[^/]+/[A-Za-z0-9_]+(\?.*)?$ ]] ||
        fail "target must be a postgresql://user@host:port/dbname URL"
    printf '%s' "$url"
}
url_dbname() {
    local base="${1%%\?*}"
    printf '%s' "${base##*/}"
}
url_with_dbname() {
    local url="$1" name="$2" base query=""
    base="${url%%\?*}"
    [[ "$url" == *\?* ]] && query="?${url#*\?}"
    printf '%s/%s%s' "${base%/*}" "$name" "$query"
}

target_url="$(normalize_url "$target_url")"
target_db="$(url_dbname "$target_url")"
[[ "$target_db" =~ ^[a-z_][a-z0-9_]{0,62}$ ]] || fail "database name must match ^[a-z_][a-z0-9_]{0,62}\$"
[[ -f "$archive" && -r "$archive" ]] || fail "archive not readable: ${archive}"
if [[ "$archive" == *.gpg ]]; then
    [[ -n "$passphrase" ]] || fail "COVERAGE_BACKUP_PASSPHRASE is needed for ${archive##*/}"
    command -v gpg >/dev/null 2>&1 || fail "gpg is needed for ${archive##*/}"
fi

gpg_home=""
created="no"
restored="no"
cleanup() {
    local status=$?
    trap - ERR EXIT
    if [[ "$created" == "yes" && ( "$status" != "0" || "$restored" != "yes" ) ]]; then
        printf 'restore: dropping %s after the failure\n' "$target_db" >&2
        admin_sql --set target="$target_db" <<'SQL' || printf 'restore: error: could not drop %s\n' "$target_db" >&2
SELECT format('DROP DATABASE IF EXISTS %I WITH (FORCE)', :'target') \gexec
SQL
    fi
    [[ -n "$gpg_home" ]] && rm -rf -- "$gpg_home"
    exit "$status"
}
on_error() {
    local status=$? line="$1"
    ((BASH_SUBSHELL > 0)) && exit "$status"
    printf 'restore: error: failed at line %s (exit %s)\n' "$line" "$status" >&2
    exit "$status"
}
trap 'on_error $LINENO' ERR
trap cleanup EXIT

# Stream the archive (decrypted in a pipe when it is a .gpg file).
read_archive() {
    if [[ "$archive" == *.gpg ]]; then
        gpg --homedir "$gpg_home" --batch --quiet --pinentry-mode loopback \
            --passphrase-file <(printf '%s' "$passphrase") --decrypt "$archive"
    else
        cat -- "$archive"
    fi
}
if [[ "$archive" == *.gpg ]]; then
    gpg_home="$(mktemp -d)"
fi

# The PostgreSQL tools for Windows end lines with CR LF; strip the CR so the
# same comparisons work under Git Bash and on Linux.
sql_opts=(--no-psqlrc --no-password --quiet --tuples-only --no-align --set ON_ERROR_STOP=1)
admin_sql() { "$psql_bin" "${sql_opts[@]}" --dbname="$(url_with_dbname "$target_url" postgres)" "$@" | tr -d '\r'; }
target_sql() { "$psql_bin" "${sql_opts[@]}" --dbname="$target_url" "$@" | tr -d '\r'; }

say "reading archive ${archive##*/}"
toc="$(read_archive | "$pg_restore_bin" --list | tr -d '\r')"
# TOC entries: "<id>; <catalog oid> <oid> TABLE <schema> <name> <owner>";
# data entries read "TABLE DATA <schema> <name>" and must not be counted.
expected="$(awk '$4 == "TABLE" && $5 != "DATA" { print $5 "." $6 }' <<<"$toc" | sort)"
schemas="$(awk '$4 == "SCHEMA" && $5 == "-" { print $6 } $4 == "TABLE" && $5 != "DATA" { print $5 }' <<<"$toc" | sort -u | paste -sd, -)"
expected_count="$(grep -c . <<<"$expected" || true)"
[[ "$expected_count" != "0" ]] || fail "the archive lists no tables"
say "archive: ${expected_count} tables in schema(s) ${schemas}"

if [[ "$create" == "1" ]]; then
    exists="$(admin_sql --set target="$target_db" <<'SQL'
SELECT count(*) FROM pg_catalog.pg_database WHERE datname = :'target';
SQL
)"
    [[ "$exists" == "0" ]] || fail "database ${target_db} already exists; choose a new name"
    say "creating database ${target_db}"
    admin_sql --set target="$target_db" <<'SQL'
SELECT format('CREATE DATABASE %I TEMPLATE template0 ENCODING %L', :'target', 'UTF8') \gexec
SQL
    created="yes"
fi

clash="$(target_sql --set schemas="$schemas" <<'SQL'
SELECT count(*) FROM pg_catalog.pg_namespace
WHERE nspname = ANY (pg_catalog.string_to_array(:'schemas', ','));
SQL
)"
[[ "$clash" == "0" ]] || fail "the target already has schema(s) from the archive (${schemas}); restore only into a fresh database"

say "restoring in one transaction"
started=$SECONDS
read_archive | "$pg_restore_bin" --exit-on-error --single-transaction --no-password --dbname="$target_url"
say "restore finished in $((SECONDS - started)) s"

# Check 1: exactly the archive's tables exist in the restored schemas.
actual="$(target_sql --set schemas="$schemas" <<'SQL' | sort
SELECT schemaname || '.' || tablename FROM pg_catalog.pg_tables
WHERE schemaname = ANY (pg_catalog.string_to_array(:'schemas', ','));
SQL
)"
if [[ "$actual" != "$expected" ]]; then
    diff <(printf '%s\n' "$expected") <(printf '%s\n' "$actual") >&2 || true
    fail "restored tables differ from the archive (< archive, > database)"
fi
say "tables match the archive: ${expected_count}"

# Check 2: the Alembic revision and the row counts per table.
for schema in ${schemas//,/ }; do
    has_version="$(target_sql --set s="$schema" <<'SQL'
SELECT pg_catalog.to_regclass(pg_catalog.quote_ident(:'s') || '.alembic_version') IS NOT NULL;
SQL
)"
    if [[ "$has_version" == "t" ]]; then
        revision="$(target_sql --set s="$schema" <<'SQL'
SELECT format('SELECT coalesce(string_agg(version_num, %L), %L) FROM %I.alembic_version', ',', '', :'s') \gexec
SQL
)"
        [[ -n "$revision" ]] || fail "${schema}.alembic_version is empty"
        say "alembic revision in ${schema}: ${revision}"
    fi
done
rows="$(target_sql --set schemas="$schemas" <<'SQL'
SELECT format('SELECT %L || %L || count(*) FROM %I.%I', schemaname || '.' || tablename, ' rows=', schemaname, tablename)
FROM pg_catalog.pg_tables
WHERE schemaname = ANY (pg_catalog.string_to_array(:'schemas', ','))
ORDER BY schemaname, tablename \gexec
SQL
)"
total=0
while read -r line; do
    [[ -z "$line" ]] && continue
    total=$((total + ${line##*rows=}))
done <<<"$rows"
say "rows restored: ${total} across ${expected_count} tables"

restored="yes"
say "sanity check passed; ${target_db} holds the restored schema(s) ${schemas}"
