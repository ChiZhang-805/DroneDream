#!/usr/bin/env bash
# Start one service from the repository root so the API and worker share SQLite.
set -euo pipefail

usage() { echo "Usage: bash tools/dev.sh backend|worker|frontend"; }
if [[ $# != 1 ]]; then usage >&2; exit 2; fi

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"
case "$1" in
  -h|--help) usage; exit 0 ;;
  frontend)
    cd apps/web
    [[ -d node_modules ]] || npm install
    exec npm run dev
    ;;
  backend)
    venv=server/api/.venv
    packages=(-e 'server/api[dev]')
    ;;
  worker)
    venv=server/worker/.venv
    packages=(-e server/api -e 'server/worker[dev]')
    ;;
  *) usage >&2; exit 2 ;;
esac

if [[ ! -x "$venv/bin/python" ]]; then
  python3 -m venv "$venv"
fi
if ! "$venv/bin/python" - "$1" <<'PY'
import importlib.util
import sys
required = ["app", "ruff", "uvicorn" if sys.argv[1] == "backend" else "drone_dream_worker"]
sys.exit(any(importlib.util.find_spec(name) is None for name in required))
PY
then
  "$venv/bin/python" -m pip install "${packages[@]}"
fi

if [[ -f "$ROOT_DIR/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$ROOT_DIR/.env"
  set +a
fi
export DATABASE_URL="${DATABASE_URL:-sqlite:///$ROOT_DIR/drone_dream.db}"
if [[ "$1" == worker ]]; then
  exec "$venv/bin/python" -m drone_dream_worker.main
fi
exec "$venv/bin/python" -m uvicorn app.main:app --reload --app-dir server/api \
  --host "${BACKEND_HOST:-127.0.0.1}" --port "${BACKEND_PORT:-8000}"
