# Shared Runtime

The desktop client uses the [product Runtime installer](../../apps/desktop/src/src/runtime_installer.rs)
and the [release keyring](../../runtime/installer/release-keys.json) from this checkout.
The [contract](runtime-base.contract.json) binds the allowed inputs by size and SHA-256.
From `core/`, run `python scripts/release/verify_runtime.py` to verify the shared source,
keyring and Rust imports before building. Flight code lives in [Core](../src/).
