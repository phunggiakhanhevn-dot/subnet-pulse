#!/usr/bin/env bash
# Collect a fresh snapshot and optionally publish the static dashboard to Surge.
# Never prints credentials. Looks for /workspace/products/.hosting_surge or
# SURGE_LOGIN + SURGE_TOKEN already in the environment.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"
PY="${ROOT}/.venv/bin/python"
if [[ ! -x "$PY" ]]; then
  python3 -m venv "$ROOT/.venv"
  "$ROOT/.venv/bin/pip" install -r "$ROOT/requirements.txt"
  PY="${ROOT}/.venv/bin/python"
fi
"$PY" collect.py "$@"

DOMAIN="subnet-pulse.surge.sh"
CREDS="${SURGE_CREDS_FILE:-/workspace/products/.hosting_surge}"
if [[ -z "${SURGE_TOKEN:-}" && -f "$CREDS" ]]; then
  # Parse KEY=value lines only; never echo the file.
  while IFS= read -r line || [[ -n "$line" ]]; do
    case "$line" in
      EMAIL=*) export SURGE_LOGIN="${line#EMAIL=}" ;;
      TOKEN=*) export SURGE_TOKEN="${line#TOKEN=}" ;;
    esac
  done < "$CREDS"
fi
if [[ -n "${SURGE_TOKEN:-}" ]]; then
  export SURGE_LOGIN="${SURGE_LOGIN:-}"
  npx --yes surge "$ROOT/web" "$DOMAIN"
else
  echo "Snapshot written. Set SURGE_LOGIN and SURGE_TOKEN (or provide $CREDS) to publish $DOMAIN." >&2
fi
