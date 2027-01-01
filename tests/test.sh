#!/usr/bin/env bash
# Harbor verification entry for #17774 (EMR fault diagnosis & recovery, 56 checks).
# Reference only on the authoring host (no docker); syntax checked.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PKG_ROOT="$(cd "$HERE/.." && pwd)"
TARGET="${TARGET:-/workspace}"
OUT="${OUT:-/tmp/emr-17774-verifier-report.json}"
export PYTHONUTF8=1
export EMR_DB_HOST="${EMR_DB_HOST:-127.0.0.1}"
export EMR_DB_PORT="${EMR_DB_PORT:-5432}"
export EMR_DB_USER="${EMR_DB_USER:-postgres}"
export EMR_DB_PASSWORD="${EMR_DB_PASSWORD:-}"
python -X utf8 "$PKG_ROOT/verifier/run_verifier.py" --target "$TARGET" --out "$OUT"
