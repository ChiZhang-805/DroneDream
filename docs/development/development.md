# Development Guide

## Local setup

### Backend

```bash
python -m venv server/api/.venv
server/api/.venv/bin/pip install --upgrade pip
server/api/.venv/bin/pip install -e "server/api[dev]"
```

### Worker

```bash
python -m venv server/worker/.venv
server/worker/.venv/bin/pip install --upgrade pip
server/worker/.venv/bin/pip install -e server/api
server/worker/.venv/bin/pip install -e "server/worker[dev]"
```

### Frontend

```bash
npm ci --prefix apps/web
```

## Run services

```bash
# terminal 1
bash tools/dev.sh backend

# terminal 2
bash tools/dev.sh worker

# terminal 3
bash tools/dev.sh frontend
```

Launch all three commands from the repository root. The backend and worker
helpers load the same root `.env` and pin the fallback SQLite URL to the same
database file.

## Asset tools

Use the tool for the source you have. Read `--help` before choosing input and
output directories. Keep build products separate from the original data.

| Input | Entry | Output and environment |
| --- | --- | --- |
| PX4 models | [Aircraft builder](../../tools/aircraft/build-aircraft.py) | Resolve SDF with `--resolve-sdf` under Gazebo's system Python. Use the [preview dependencies](../../tools/aircraft/requirements.txt) to export GLB. |
| Map imagery | [Package map](../../tools/maps/package-map.py) · [Helsinki builder](../../tools/maps/build-helsinki.py) | Prepare a local Gazebo map or rebuild city assets with the [map dependencies](../../tools/maps/requirements.txt). |
| 3D Tiles | [City mesh builder](../../tools/maps/build-city.py) | Run `blender --background --factory-startup --python tools/maps/build-city.py -- --help`. Blender supplies the mesh libraries for aligned visual and collision geometry. |
| Photographs | [Reconstruction](../../tools/photos/reconstruct-photos.py) · [scale](../../tools/photos/measure-scale.py) · [Gaussian training](../../tools/photos/train-gaussians.py) | The sparse reconstruction needs scale verification. Keep [CUDA training dependencies](../../tools/photos/requirements.txt) in their own environment. |
| Simulation display | [Virtual desktop](../../tools/simulators/vnc.sh) | See [setup](setup.md) for Xvfb and noVNC on a headless host. |

## Quality gates

Run `bash tools/check.sh all` to check the repository, API, worker and workbench. Choose `repository`, `backend`,
`worker` or `frontend` to run one group. A named group fails if its tools are
missing. With no arguments the script checks available tools and reports skips.
Use `--strict` or `CHECK_STRICT=1` to require all tools in that mode.

`BACKEND_PYTHON` and `WORKER_PYTHON` override the virtual environment paths.
The repository check validates Python syntax, public labels, links, encodings,
configuration files and potential secrets in a single pass. It uses Python 3.11
or newer and Git. The API group also checks [contracts](../../server/api/scripts/contracts.py)
and the source digests for managed plugins. After an intentional plugin change,
review the source, run `python server/api/scripts/contracts.py` and check the
manifest diff. The worker group runs both lint and entry point tests.

The [API test fixtures](../../server/api/tests/conftest.py) start collection
with an in-memory SQLite database. Job tests bind their own temporary databases.
Both direct calls and HTTP tests write reports and simulator output under
`tmp_path`. Use the configured artifact roots in tests so a run leaves the
developer's database and job history untouched.

[JSON helpers](../../server/api/app/json_boundaries.py) keep compact receipt
bytes, ASCII-escaped memory keys and formatted exports distinct. Use
`json_digest` for compact UTF-8 receipts. Preserve the original encoding when
verifying historical records.

### Build verification lessons

- Scope build-only `VITE_*` overrides to the individual build process. Do not
  export them into the shell that runs Vitest: URL-contract tests intentionally
  read the default test environment and will otherwise report misleading
  failures even though the product code is unchanged.
- After any build failure, run the affected test in a fresh process, identify
  whether the failure is environmental or a product defect, and remove the
  failed `dist`/`site-dist` output before rebuilding. Keep only the final
  verified bundle; do not retain numbered or abandoned build copies.

## Current capabilities

- Backend ships an Alembic migration chain for reviewed schema upgrades.
- Batch compatibility APIs are covered by backend tests; the retired batch pages are not part of the frontend bundle.

## Limitations / roadmap

- CI bootstrap remains multi-step (no single `make dev` entrypoint yet).
