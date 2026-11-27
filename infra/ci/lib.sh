# shellcheck shell=bash
# Pinned versions and helpers shared by the CI scripts and the GitHub Actions
# workflows. Sourced, never executed.

COVERAGE_UV_VERSION="0.11.21"
COVERAGE_NODE_VERSION="24.21.0"
COVERAGE_PNPM_VERSION="10.19.0"

# PostgreSQL Debian/Ubuntu repository (apt.postgresql.org), key ACCC4CF8;
# fingerprint fetched and checked on 2026-11-27.
COVERAGE_PGDG_KEY_URL="https://www.postgresql.org/media/keys/ACCC4CF8.asc"
COVERAGE_PGDG_KEY_FPR="B97B0AFCAA1A47F044F244A07FCC7D46ACCC4CF8"

die() {
    printf 'ERROR: %s\n' "$*" >&2
    exit 1
}

# single_key_fingerprint <key-file>: the fingerprint of the only primary key in
# an OpenPGP key file, read without touching any keyring. Fails when the file
# holds no key or more than one primary key, so an extra key can never ride
# along with the pinned one.
single_key_fingerprint() {
    local home listing count
    home="$(mktemp -d)"
    listing="$(gpg --homedir "$home" --batch --quiet --show-keys --with-colons --with-fingerprint "$1" 2>/dev/null || true)"
    rm -rf -- "$home"
    count="$(awk -F: '$1 == "pub"' <<<"$listing" | wc -l | tr -d '[:space:]')"
    if [[ "$count" != "1" ]]; then
        printf 'key file %s holds %s primary keys; exactly one is allowed\n' "$1" "$count" >&2
        return 1
    fi
    awk -F: '$1 == "pub" { want = 1; next } want && $1 == "fpr" { print $10; exit }' <<<"$listing"
}

# install_pgdg_packages <package>...: PostgreSQL packages (e.g. postgresql-17,
# postgresql-client-17) from the PGDG apt repository, after pinning its signing
# key with the single-key check above. Needs sudo.
install_pgdg_packages() {
    local key=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc tmp fpr codename
    tmp="$(mktemp)"
    curl --proto '=https' --tlsv1.2 --fail --silent --show-error --location -o "$tmp" "$COVERAGE_PGDG_KEY_URL"
    fpr="$(single_key_fingerprint "$tmp")" || die "PGDG key file rejected"
    [[ "$fpr" == "$COVERAGE_PGDG_KEY_FPR" ]] || die "PGDG key fingerprint ${fpr}, expected ${COVERAGE_PGDG_KEY_FPR}"
    sudo install -D -m 0644 "$tmp" "$key"
    rm -f -- "$tmp"
    codename="$(. /etc/os-release && printf '%s' "$VERSION_CODENAME")"
    printf 'deb [signed-by=%s] https://apt.postgresql.org/pub/repos/apt %s-pgdg main\n' "$key" "$codename" |
        sudo tee /etc/apt/sources.list.d/pgdg.list >/dev/null
    sudo apt-get update
    sudo apt-get install --yes --no-install-recommends "$@"
}

# toolchain_channel <rust-toolchain.toml>: the pinned channel, e.g. 1.87.0.
toolchain_channel() {
    sed -n 's/^[[:space:]]*channel[[:space:]]*=[[:space:]]*"\([^"]*\)".*/\1/p' "$1" | head -n 1
}
