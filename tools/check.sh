#!/usr/bin/env bash
# No target runs the available checks. An explicit target requires its toolchain.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

usage() { echo "Usage: bash tools/check.sh [--strict] [all|repository|backend|worker|frontend]"; }
strict="${CHECK_STRICT:-0}"
target=
for arg in "$@"; do
  case "$arg" in
    -h|--help) usage; exit 0 ;;
    --strict) strict=1 ;;
    all|repository|backend|worker|frontend)
      if [[ -n "$target" ]]; then usage >&2; exit 2; fi
      target="$arg"
      strict=1
      ;;
    *) usage >&2; exit 2 ;;
  esac
done

status=0
selected() { [[ "${target:-all}" == all || "$target" == "$1" ]]; }
run() {
  local label="$1"
  shift
  echo "==> $label"
  if ! "$@"; then echo "$label failed" >&2; status=1; fi
}
missing() {
  if [[ "$strict" == 1 ]]; then
    echo "Missing $1. $2" >&2
    status=1
  else
    echo "Skipped $1. $2"
  fi
}

backend="${BACKEND_PYTHON:-server/api/.venv/bin/python}"
worker="${WORKER_PYTHON:-server/worker/.venv/bin/python}"
if selected repository || [[ "$target" == backend ]]; then
  if [[ -x "$backend" ]]; then
    run repository "$backend" -B tools/check-repository.py
  elif command -v python3 >/dev/null; then
    run repository python3 -B tools/check-repository.py
  else
    missing Python "Install Python 3.11 or newer."
  fi
fi
if selected backend; then
  if [[ -x "$backend" ]]; then
    run "Managed plugins and contracts" "$backend" -B server/api/scripts/contracts.py --check
    run "API lint" "$backend" -m ruff check --no-cache --config server/api/pyproject.toml server/api tools/simulators
    run "API types" "$backend" -m mypy --config-file server/api/pyproject.toml server/api/app
    run "API tests" "$backend" -B -m pytest -p no:cacheprovider server/api
  else
    missing backend "Set BACKEND_PYTHON or install server/api[dev] in server/api/.venv."
  fi
fi
if selected worker; then
  if [[ -x "$worker" ]]; then
    run "Worker lint" "$worker" -m ruff check --no-cache server/worker
    run "Worker tests" "$worker" -B -m pytest -p no:cacheprovider server/worker/tests
  else
    missing worker "Set WORKER_PYTHON or install server/api and server/worker[dev] in server/worker/.venv."
  fi
fi
if selected frontend; then
  if command -v npm >/dev/null && [[ -d apps/web/node_modules ]]; then
    for task in typecheck lint build test; do
      run "Web $task" npm --prefix apps/web run -s "$task"
    done
  else
    missing frontend "Install Node.js and run npm ci in apps/web."
  fi
fi
exit "$status"
