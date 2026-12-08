#!/usr/bin/env bash
# factum-rs 2.6.0 and Gemino 2.11.0 through their library-path harnesses on the
# report dataset (docs/report/dataset), for .github/workflows/library-harness-dataset.yml.
# ADR 0010: these runs call the routine each GUI invokes, not the GUI.
#
#   library-harness-dataset.sh build-factum
#       Downloads the factum 2.6.0 vendored source release, checks its SHA-256,
#       extracts it to tools/factum-harness/factum-src, seeds Cargo.lock with the
#       release's own, then tests and builds the harness offline from the
#       vendored crates. Needs the Rust toolchain of rust-toolchain.toml.
#
#   library-harness-dataset.sh build-gemino <work-dir>
#       Fetches Gemino at the pinned commit into <work-dir>/gemino (and checks
#       HEAD), creates a throwaway virtual environment <work-dir>/venv with the
#       harness requirements (which pin the pyaff4 fork commit), runs the
#       harness unit tests and writes the launcher <work-dir>/gemino-harness.
#       The environment is never part of the workspace pyproject.toml or uv.lock.
#
#   library-harness-dataset.sh run <factum-rs-library|gemino-library> <launcher> <output-dir>
#       Runs the harness on the 48 stored mutated containers
#       (`coverage-lab run --verifier <key> --recipes`) and writes runs.json,
#       runs.csv, the four coverage matrices and run-info.txt.

set -Eeuo pipefail

usage() {
    printf 'usage: %s build-factum\n       %s build-gemino <work-dir>\n       %s run <key> <launcher> <output-dir>\n' \
        "$(basename -- "$0")" "$(basename -- "$0")" "$(basename -- "$0")" >&2
    exit 2
}
die() {
    printf 'library-harness-dataset: %s\n' "$*" >&2
    exit 1
}

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."
repo_root="$(pwd)"
dataset="docs/report/dataset"
hashes=(sha256 sha512)
forms=(cms raw)
cli=(uv run --locked --package coverage-cli coverage-lab)

factum_dir="tools/factum-harness"
factum_url="https://github.com/overcuriousity/factum-rs/releases/download/v2.6.0/factum-2.6.0-vendored-source.tar.gz"
factum_sha256="d09c534a084501a118d1dfe328d1e6e6de8b53e327750e64cd09bb2acd21a32b"

gemino_url="https://github.com/fservida/gemino.git"
gemino_tag="v2.11.0"
gemino_commit="7f36d1a5011fb4afcddc3aa400d6c952669fa9eb"
gemino_dir="tools/gemino-harness"

build_factum() {
    local tarball source
    tarball="$(mktemp)"
    trap 'rm -f -- "$tarball"' RETURN
    curl --proto '=https' --tlsv1.2 -fsSL -o "$tarball" "$factum_url"
    [[ "$(sha256sum -- "$tarball" | cut -d ' ' -f 1)" == "$factum_sha256" ]] ||
        die "the factum source release does not match SHA-256 ${factum_sha256}"
    rm -rf -- "${factum_dir}/factum-src"
    mkdir -p -- "${factum_dir}/factum-src"
    tar -xzf "$tarball" -C "${factum_dir}/factum-src"
    source="${factum_dir}/factum-src/factum-2.6.0-vendored-source"
    [[ -f "${source}/Cargo.toml" && -d "${source}/vendor" ]] || die "unexpected layout of the factum release"
    grep -q '^version = "2.6.0"$' "${source}/Cargo.toml" || die "the release is not factum 2.6.0"
    # The harness resolves its dependencies from the release's own lock file; cargo
    # adds the harness package to it (no --locked: the lock is the release's, not ours).
    cp -- "${source}/Cargo.lock" "${factum_dir}/Cargo.lock"
    (
        cd -- "$factum_dir"
        cargo test --offline
        cargo build --offline --release
    )
}

build_gemino() {
    local work="$1" venv source
    mkdir -p -- "$work"
    work="$(cd -- "$work" && pwd)"
    source="${work}/gemino"
    venv="${work}/venv"
    rm -rf -- "$source" "$venv"
    git init --quiet "$source"
    git -C "$source" remote add origin "$gemino_url"
    git -C "$source" fetch --quiet --depth 1 origin "$gemino_commit"
    git -C "$source" checkout --quiet --detach FETCH_HEAD
    [[ "$(git -C "$source" rev-parse HEAD)" == "$gemino_commit" ]] ||
        die "Gemino HEAD is not ${gemino_commit}"
    grep -q '^VERSION = "2.11.0"$' "${source}/src/main/python/gemino/vars.py" ||
        die "the checkout is not Gemino 2.11.0 (${gemino_tag})"
    uv venv --quiet --python 3.13 "$venv"
    # Build tools first; fastchunking and aff4-snappy are built from source.
    VIRTUAL_ENV="$venv" uv pip install --quiet "setuptools==81.0.0" "wheel==0.46.1" "pybindgen==0.22.1"
    VIRTUAL_ENV="$venv" uv pip install --quiet --no-build-isolation -r "${gemino_dir}/requirements.txt"
    "${venv}/bin/python" -I "${gemino_dir}/test_gemino_harness.py"
    {
        printf '#!/usr/bin/env bash\n'
        printf 'export GEMINO_SRC=%q\n' "${source}/src/main/python"
        printf 'export QT_QPA_PLATFORM=offscreen\n'
        printf 'exec %q -I %q "$@"\n' "${venv}/bin/python" "${repo_root}/${gemino_dir}/gemino_harness.py"
    } >"${work}/gemino-harness"
    chmod 0755 "${work}/gemino-harness"
}

run_info() {
    local key="$1" launcher="$2"
    printf 'verifier key       %s\n' "$key"
    printf 'path               library (the routine the GUI calls; the GUI was not run)\n'
    printf 'workflow run       %s (attempt %s)\n' "${GITHUB_RUN_ID:-none}" "${GITHUB_RUN_ATTEMPT:-none}"
    if [[ -n "${GITHUB_RUN_ID:-}" ]]; then
        printf 'run URL            %s/%s/actions/runs/%s\n' \
            "${GITHUB_SERVER_URL:-}" "${GITHUB_REPOSITORY:-}" "$GITHUB_RUN_ID"
    fi
    printf 'commit             %s\n' "${GITHUB_SHA:-$(git rev-parse HEAD 2>/dev/null || printf unknown)}"
    printf 'ref                %s\n' "${GITHUB_REF:-none}"
    printf 'finished (UTC)     %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    printf 'runner OS          %s (%s)\n' \
        "$( (. /etc/os-release && printf '%s' "$PRETTY_NAME") 2>/dev/null || printf unknown)" "$(uname -srm)"
    printf 'runner image       %s %s\n' "${ImageOS:-unknown}" "${ImageVersion:-unknown}"
    case "$key" in
    factum-rs-library)
        printf 'factum source      %s sha256 %s\n' "$factum_url" "$factum_sha256"
        printf 'rustc              %s\n' "$(cd -- "$factum_dir" && rustc --version)"
        printf 'cargo              %s\n' "$(cd -- "$factum_dir" && cargo --version)"
        printf 'harness binary     %s\n' "$(sha256sum -- "$launcher" | cut -d ' ' -f 1)"
        printf 'Cargo.lock         %s\n' "$(sha256sum -- "${factum_dir}/Cargo.lock" | cut -d ' ' -f 1)"
        ;;
    gemino-library)
        printf 'gemino             %s commit %s\n' "$gemino_tag" "$gemino_commit"
        printf 'harness            gemino_harness.py sha256 %s\n' \
            "$(sha256sum -- "${gemino_dir}/gemino_harness.py" | cut -d ' ' -f 1)"
        printf 'requirements       sha256 %s\n' "$(sha256sum -- "${gemino_dir}/requirements.txt" | cut -d ' ' -f 1)"
        printf 'installed packages\n'
        VIRTUAL_ENV="$(dirname -- "$launcher")/venv" uv pip freeze | sed 's/^/  /'
        ;;
    esac
    printf 'uv                 %s\n' "$(uv --version)"
    printf 'python (CLI)       %s\n' "$(uv run --locked --package coverage-cli python --version)"
    printf 'coverage-lab       %s\n' "$("${cli[@]}" version)"
}

run_dataset() {
    local key="$1" launcher="$2" out="$3" variable hash form
    case "$key" in
    factum-rs-library) variable="COVERAGE_FACTUM_HARNESS" ;;
    gemino-library) variable="COVERAGE_GEMINO_HARNESS" ;;
    *) die "unknown verifier key ${key}" ;;
    esac
    [[ -f "$launcher" && -x "$launcher" ]] || die "${launcher} is not an executable file"
    launcher="$(cd -- "$(dirname -- "$launcher")" && pwd)/$(basename -- "$launcher")"
    out="$(mkdir -p -- "$out" && cd -- "$out" && pwd)"
    env "${variable}=${launcher}" "${cli[@]}" run \
        "${dataset}/reference/reference-cms.aff4l" "${dataset}/reference/reference-raw.aff4l" \
        --verifier "$key" --recipes "${dataset}/mutated" \
        --format json --output "${out}/runs.json" --csv-output "${out}/runs.csv"
    for hash in "${hashes[@]}"; do
        for form in "${forms[@]}"; do
            {
                printf '== %s / %s\n' "$hash" "$form"
                "${cli[@]}" matrix "${out}/runs.json" --hash "$hash" --signature-form "$form"
            } >"${out}/matrix-${hash}-${form}.txt"
            cat -- "${out}/matrix-${hash}-${form}.txt"
        done
    done
    run_info "$key" "$launcher" >"${out}/run-info.txt"
    printf '== run-info.txt\n'
    cat -- "${out}/run-info.txt"
}

(($# >= 1)) || usage
case "$1" in
build-factum)
    (($# == 1)) || usage
    build_factum
    ;;
build-gemino)
    (($# == 2)) || usage
    build_gemino "$2"
    ;;
run)
    (($# == 4)) || usage
    run_dataset "$2" "$3" "$4"
    ;;
*) usage ;;
esac
