#!/usr/bin/env bash
set -euo pipefail

# upm runs with the PyPI credentials, so review its changes before moving the pin.
UPM="github.com/KingAkeem/upm/cmd/upm@6f691e7546bee2ddb1c3f25bad7ab7d422bad513"

usage() {
    cat <<'EOF'
Usage:
  scripts/publish.sh [--check|--dry-run]

By default this publishes the current pyproject.toml version to PyPI with upm,
which builds, validates, and uploads it. Use --check or --dry-run to build and
validate without uploading.

Requires Go 1.20 or newer and the Python packages build and twine.
Set UPM_PYTHON to choose the Python interpreter (default: python3).
EOF
}

mode=--execute
case "${1:-}" in
    ""|"--upload")
        ;;
    "--check"|"--dry-run")
        mode=--check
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

# Twine prompts for the token if the environment, .pypirc, and keyring have none.
export TWINE_USERNAME="${TWINE_USERNAME:-__token__}"
go run "$UPM" publish -n torbot -r pypi "$mode"
