# Shared Runtime Base

The Core development shell reuses the same `DroneDreamRuntime` installer core as
the five public DroneDream desktop editions. The pinned source lives in the
`shared/dronedream-runtime-source` Git submodule; `runtime-base.contract.json`
binds its commit, selected source files, hashes, release manifest, and active
Ed25519 verification key.

The desktop imports the upstream installer modules directly. This preserves
the reviewed manifest verification, resumable range download, archive hashing,
WSL import, health checking, upgrade rollback, diagnostics, and cross-product
operation lease instead of maintaining a Core-only copy.

Initialize a new checkout with:

```powershell
git submodule update --init --recursive
python scripts/release/verify_runtime.py
```

Updating the pin is a reviewed operation: update the gitlink, recompute the
contract hashes using canonical LF text bytes, run the source verifier, Rust checks, frontend tests, and a
Windows installer build. Never advance the submodule implicitly during a
normal application build.

The shared Runtime module owns WSL commands, Windows path conversion and the
idle guard used before upgrades. Engine Pack activation calls those same guards.
The contract also binds compiled restore scripts, the legacy idle check and test inputs. The product's
signed API session check belongs to its API bridge; the Core shell does not
replace that check with a successful stub.
