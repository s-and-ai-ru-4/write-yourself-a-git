#!/usr/bin/env bash
# R21-T039: repeatable entry point. Runs the build, the native test, and the Python check.
# Stops on the first failure, propagates its exit status, and removes its temp directory on exit.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
export WYAG_TMP="$TMP"

cd "$ROOT"
echo "run-checks: temp dir $TMP"
make program
make test
python3 work/R21-T039/check.py
echo "run-checks: all steps passed"
