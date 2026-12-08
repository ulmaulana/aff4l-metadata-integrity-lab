#!/usr/bin/env bash
# aff4-forensic 0.1.2 on the report dataset (docs/report/dataset), for
# .github/workflows/aff4-forensic-dataset.yml. ADR 0006: the aff4-forensic
# column is filled by CLI runs on Linux, where the harness is built.
#
#   aff4-forensic-dataset.sh verify <output-dir>
#       Checks that the dataset bytes are the recorded ones: each reference
#       container's SHA-256 equals the digest in its .build.json and in the
#       dataset README, and replaying each stored recipe on its reference
#       (`coverage-lab replay`, which also checks the recipe's source digest)
#       gives a file byte-identical to the stored mutated container. Writes
#       SHA256SUMS of every container. Fails on the first difference.
#
#   aff4-forensic-dataset.sh run <harness-binary> <output-dir>
#       Runs aff4-forensic on the 48 stored mutated containers (12 mutations x
#       2 signature forms x 2 hash profiles) with
#       `coverage-lab run --verifier aff4-forensic --recipes`, which replays
#       each recipe and requires its stored container byte for byte. Writes
#       runs.json and runs.csv from that one execution, the four coverage
#       matrices (`coverage-lab matrix`) and run-info.txt.

set -Eeuo pipefail

usage() {
    printf 'usage: %s verify <output-dir>\n       %s run <harness-binary> <output-dir>\n' \
        "$(basename -- "$0")" "$(basename -- "$0")" >&2
    exit 2
}
die() {
    printf 'aff4-forensic-dataset: %s\n' "$*" >&2
    exit 1
}

cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."
dataset="docs/report/dataset"
harness_dir="tools/aff4-forensic-harness"
forms=(cms raw)
hashes=(sha256 sha512)
mutations=(M1 M2 M3 M4 M5 M6 M7 M8 M9 M10 M11 M12)
cli=(uv run --locked --package coverage-cli coverage-lab)

absolute_dir() {
    mkdir -p -- "$1"
    (cd -- "$1" && pwd)
}

verify_dataset() {
    local out="$1" form reference build expected_build expected_readme actual
    local hash mutation stem replayed count=0
    work="$(mktemp -d)"
    trap 'rm -rf -- "$work"' EXIT

    printf '== reference containers ==\n'
    for form in "${forms[@]}"; do
        reference="${dataset}/reference/reference-${form}.aff4l"
        build="${dataset}/reference/reference-${form}.build.json"
        [[ -f "$reference" && -f "$build" ]] || die "missing ${reference} or ${build}"
        actual="$(sha256sum -- "$reference" | cut -d ' ' -f 1)"
        expected_build="$(sed -n 's/^[[:space:]]*"digest":[[:space:]]*"\([0-9a-f]\{64\}\)".*/\1/p' "$build")"
        expected_readme="$(grep -F "\`reference-${form}.aff4l\`" "${dataset}/README.md" |
            grep -o '[0-9a-f]\{64\}' | head -n 1 || true)"
        [[ -n "$expected_build" && -n "$expected_readme" ]] ||
            die "no recorded digest for ${reference}"
        [[ "$actual" == "$expected_build" ]] ||
            die "${reference}: SHA-256 ${actual}, ${build} records ${expected_build}"
        [[ "$actual" == "$expected_readme" ]] ||
            die "${reference}: SHA-256 ${actual}, the dataset README records ${expected_readme}"
        printf 'ok  %s  %s\n' "$actual" "$reference"
    done

    printf '== mutated containers (replay of each stored recipe) ==\n'
    for form in "${forms[@]}"; do
        reference="${dataset}/reference/reference-${form}.aff4l"
        for hash in "${hashes[@]}"; do
            for mutation in "${mutations[@]}"; do
                stem="reference-${form}-${mutation}-${hash}"
                [[ -f "${dataset}/mutated/${stem}.aff4l" && -f "${dataset}/mutated/${stem}.recipe.json" ]] ||
                    die "missing ${stem}.aff4l or ${stem}.recipe.json"
                replayed="${work}/${stem}.aff4l"
                "${cli[@]}" replay "$reference" "${dataset}/mutated/${stem}.recipe.json" "$replayed" >/dev/null
                cmp -s -- "$replayed" "${dataset}/mutated/${stem}.aff4l" ||
                    die "${stem}.aff4l differs from the replay of ${stem}.recipe.json"
                printf 'ok  %s  %s\n' "$(sha256sum -- "$replayed" | cut -d ' ' -f 1)" "$stem.aff4l"
                count=$((count + 1))
            done
        done
    done
    ((count == 48)) || die "expected 48 mutated containers, checked ${count}"

    (cd -- "$dataset" && sha256sum -- reference/*.aff4l mutated/*.aff4l) >"${out}/SHA256SUMS"
    printf '%d mutated containers are byte-identical to their recipes; SHA256SUMS written\n' "$count"
}

run_info() {
    local harness="$1"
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
    # rustc and cargo resolve the toolchain from the harness's rust-toolchain.toml.
    printf 'rustc              %s\n' "$(cd -- "$harness_dir" && rustc --version)"
    printf 'cargo              %s\n' "$(cd -- "$harness_dir" && cargo --version)"
    printf 'harness            %s %s\n' "$(sed -n 's/^name = "\(.*\)"/\1/p' "${harness_dir}/Cargo.toml" | head -n 1)" \
        "$(sed -n 's/^version = "\(.*\)"/\1/p' "${harness_dir}/Cargo.toml" | head -n 1)"
    printf 'harness binary     %s\n' "$(sha256sum -- "$harness" | cut -d ' ' -f 1)"
    printf 'Cargo.lock         %s\n' "$(sha256sum -- "${harness_dir}/Cargo.lock" | cut -d ' ' -f 1)"
    printf 'uv                 %s\n' "$(uv --version)"
    printf 'python             %s\n' "$(uv run --locked --package coverage-cli python --version)"
    printf 'coverage-lab       %s\n' "$("${cli[@]}" version)"
}

run_dataset() {
    local harness="$1" out="$2" hash form
    [[ -x "$harness" ]] || die "${harness} is not an executable file"
    COVERAGE_AFF4_FORENSIC_HARNESS="$harness" "${cli[@]}" run \
        "${dataset}/reference/reference-cms.aff4l" "${dataset}/reference/reference-raw.aff4l" \
        --verifier aff4-forensic --recipes "${dataset}/mutated" \
        --format json --output "${out}/runs.json" --csv-output "${out}/runs.csv"
    for hash in "${hashes[@]}"; do
        for form in "${forms[@]}"; do
            # The same layout as docs/report/experiment-results/matrix-*.txt.
            {
                printf '== %s / %s\n' "$hash" "$form"
                "${cli[@]}" matrix "${out}/runs.json" --hash "$hash" --signature-form "$form"
            } >"${out}/matrix-${hash}-${form}.txt"
            cat -- "${out}/matrix-${hash}-${form}.txt"
        done
    done
    run_info "$harness" >"${out}/run-info.txt"
    printf '== run-info.txt\n'
    cat -- "${out}/run-info.txt"
}

(($# >= 1)) || usage
case "$1" in
verify)
    (($# == 2)) || usage
    verify_dataset "$(absolute_dir "$2")"
    ;;
run)
    (($# == 3)) || usage
    # Checked before the path is resolved, so a missing directory is reported as
    # the path given, and before the output directory is created.
    [[ -f "$2" && -x "$2" ]] || die "$2 is not an executable file"
    harness="$(cd -- "$(dirname -- "$2")" && pwd)/$(basename -- "$2")"
    run_dataset "$harness" "$(absolute_dir "$3")"
    ;;
*) usage ;;
esac
