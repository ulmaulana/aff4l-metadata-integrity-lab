#!/usr/bin/env bash
# Dump the lab's schema to one custom-format archive, optionally encrypted.
#
# Usage: backup.sh <output-file>
#
# Used by .github/workflows/backup.yml (nightly, Supabase through the session
# pooler) and by the restore drill in infra/ci/ci.sh. The dump streams through
# gpg when a passphrase is given, so no unencrypted copy is written to disk.
# The archive is then read back (decrypted in a pipe) with `pg_restore --list`
# before the script reports success. Exits non-zero on any failure and removes
# a partial output file.
#
# Environment:
#   COVERAGE_BACKUP_DATABASE_URL  libpq URL of the database (required; the
#                                 SQLAlchemy form postgresql+psycopg:// is accepted)
#   COVERAGE_BACKUP_SCHEMA        schema to dump (default: coverage)
#   COVERAGE_BACKUP_PASSPHRASE    when set: encrypt with gpg --symmetric AES256;
#                                 <output-file> must then end in .gpg
#   COVERAGE_PG_BIN               directory with pg_dump and pg_restore (default: PATH)
#
# Log lines are JSON and contain no connection string, passphrase, row data or
# personal data: event names, the file name, sizes and counts only.

set -Eeuo pipefail
umask 077

json_escape() {
    local value="$1"
    value="${value//\\/\\\\}"
    value="${value//\"/\\\"}"
    printf '%s' "$value"
}

# log <level> <event> [<key> <value>]...
log() {
    local level="$1" event="$2" line
    shift 2
    line="{\"ts\":\"$(date -u +%Y-%m-%dT%H:%M:%SZ)\",\"level\":\"${level}\",\"service\":\"coverage-backup\",\"event\":\"${event}\""
    while (($# >= 2)); do
        line+=",\"$1\":\"$(json_escape "$2")\""
        shift 2
    done
    printf '%s}\n' "$line" >&2
}

output=""
on_error() {
    local status=$? line="$1"
    # Inside $(...) only propagate the status; the main shell logs once.
    ((BASH_SUBSHELL > 0)) && exit "$status"
    if [[ -n "$output" && -e "$output" ]]; then
        rm -f -- "$output"
    fi
    log error backup_failed exit_code "$status" line "$line"
    exit "$status"
}
trap 'on_error $LINENO' ERR

if (($# != 1)); then
    printf 'usage: %s <output-file>\n' "$(basename -- "$0")" >&2
    exit 2
fi
target="$1"
schema="${COVERAGE_BACKUP_SCHEMA:-coverage}"
database="${COVERAGE_BACKUP_DATABASE_URL:-}"
passphrase="${COVERAGE_BACKUP_PASSPHRASE:-}"
pg_bin="${COVERAGE_PG_BIN:-}"

tool() {
    if [[ -n "$pg_bin" ]]; then
        printf '%s/%s' "$pg_bin" "$1"
    else
        command -v "$1" || printf '%s' "$1"
    fi
}

if [[ -z "$database" ]]; then
    log error invalid_configuration setting COVERAGE_BACKUP_DATABASE_URL
    exit 2
fi
if ! [[ "$schema" =~ ^[a-z_][a-z0-9_]{0,62}$ ]]; then
    log error invalid_configuration setting COVERAGE_BACKUP_SCHEMA
    exit 2
fi
if [[ -n "$passphrase" && "$target" != *.gpg ]]; then
    log error invalid_configuration setting output_name reason "encrypted output must end in .gpg"
    exit 2
fi
if [[ -e "$target" ]]; then
    log error output_exists file "$(basename -- "$target")"
    exit 2
fi
# SQLAlchemy-style URLs (postgresql+psycopg://) are not libpq URIs.
if [[ "$database" =~ ^postgres(ql)?\+[A-Za-z0-9_]+:// ]]; then
    database="postgresql://${database#*://}"
fi

pg_dump_bin="$(tool pg_dump)"
pg_restore_bin="$(tool pg_restore)"
for binary in "$pg_dump_bin" "$pg_restore_bin"; do
    if [[ ! -x "$binary" && ! -x "${binary}.exe" ]]; then
        log error tool_missing tool "$(basename -- "$binary")"
        exit 3
    fi
done
if [[ -n "$passphrase" ]] && ! command -v gpg >/dev/null 2>&1; then
    log error tool_missing tool gpg
    exit 3
fi

# gpg reads the passphrase from a pipe (process substitution), never from the
# command line or a file; a throwaway home keeps the runner's keyring untouched.
gpg_home=""
cleanup() { [[ -n "$gpg_home" ]] && rm -rf -- "$gpg_home"; }
trap cleanup EXIT
encrypt() {
    gpg --homedir "$gpg_home" --batch --quiet --yes --pinentry-mode loopback \
        --passphrase-file <(printf '%s' "$passphrase") \
        --symmetric --cipher-algo AES256 --output - -
}
decrypt() {
    gpg --homedir "$gpg_home" --batch --quiet --pinentry-mode loopback \
        --passphrase-file <(printf '%s' "$passphrase") --decrypt "$1"
}
if [[ -n "$passphrase" ]]; then
    gpg_home="$(mktemp -d)"
fi

started=$SECONDS
output="$target"
log info backup_started file "$(basename -- "$target")" schema "$schema" encrypted "$([[ -n "$passphrase" ]] && echo yes || echo no)"

dump=("$pg_dump_bin" --format=custom --no-password --schema="$schema" --dbname="$database")
if [[ -n "$passphrase" ]]; then
    "${dump[@]}" | encrypt >"$target"
else
    "${dump[@]}" >"$target"
fi

# Read the archive back before reporting success.
if [[ -n "$passphrase" ]]; then
    toc="$(decrypt "$target" | "$pg_restore_bin" --list | tr -d '\r')"
else
    toc="$("$pg_restore_bin" --list "$target" | tr -d '\r')"
fi
tables="$(awk '$4 == "TABLE" && $5 != "DATA"' <<<"$toc" | wc -l | tr -d '[:space:]')"
if [[ "$tables" == "0" ]]; then
    log error backup_empty file "$(basename -- "$target")" schema "$schema"
    rm -f -- "$target"
    exit 4
fi

size="$(wc -c <"$target" | tr -d '[:space:]')"
output=""
log info backup_completed file "$(basename -- "$target")" bytes "$size" tables "$tables" \
    seconds "$((SECONDS - started))"
