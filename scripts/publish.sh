#!/usr/bin/env bash
set -euo pipefail

# upm has no tagged releases, so it is built from a pinned commit.
# It runs with the PyPI credentials, so review the changes before moving the pin.
UPM_REPO="https://github.com/KingAkeem/upm"
UPM_COMMIT="3eb08a31bf3ac8501aceb24962bffb13566a0ad7"

usage() {
    cat <<'EOF'
Usage:
  scripts/publish.sh [--check|--dry-run]

By default this publishes the current pyproject.toml version to PyPI with upm,
which builds, validates, and uploads it. Use --check or --dry-run to build and
validate without uploading.

Requires git, Go 1.20 or newer, and the Python packages build and twine.
Set UPM to the path of an upm executable to use it instead of building one.
Set UPM_PYTHON to choose the Python interpreter (default: python3).
EOF
}

upload=true
case "${1:-}" in
    ""|"--upload")
        ;;
    "--check"|"--dry-run")
        upload=false
        ;;
    "-h"|"--help")
        usage
        exit 0
        ;;
    *)
        usage >&2
        exit 2
        ;;
esac

# upm publishes the project in the working directory.
cd "$(dirname "${BASH_SOURCE[0]}")/.."

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

upm="${UPM:-}"
if [[ -z "$upm" ]]; then
    git init --quiet "$work/upm"
    git -C "$work/upm" fetch --quiet --depth 1 "$UPM_REPO" "$UPM_COMMIT"
    git -C "$work/upm" checkout --quiet FETCH_HEAD
    go build -C "$work/upm" -o "$work/upm-bin" ./cmd/main
    upm="$work/upm-bin"
fi

if [[ "$upload" == true ]]; then
    # Twine prompts for the token if the environment, .pypirc, and keyring have none.
    export TWINE_USERNAME="${TWINE_USERNAME:-__token__}"
    "$upm" publish -n torbot -r pypi --execute
else
    # upm's dry run only prints the plan, so build and validate here.
    "$upm" publish -n torbot -r pypi --dry-run
    "${UPM_PYTHON:-python3}" -m build --outdir "$work/dist"
    twine check "$work/dist/"*
    echo "Package artifacts are valid. Run scripts/publish.sh to publish them to PyPI."
fi
