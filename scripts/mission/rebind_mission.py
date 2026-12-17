"""Bind one development mission input to current qualified asset identities."""

from __future__ import annotations

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from dronedream_agent_app.assets.importer import AssetImportService
from dronedream_agent_app.assets.resolver import (
    rebind_development_mission_input_to_map,
    rebind_development_mission_input_to_qualified_vehicle,
    resolve_bundled_pair,
    resolve_versioned_map,
    resolve_versioned_vehicle,
)
from dronedream_agent_app.storage import AppStore


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-development-input", type=Path, required=True)
    parser.add_argument("--default-assets-root", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument(
        "--bind-qualified-vehicle",
        action="store_true",
        help=(
            "Replace the development vehicle identity with the selected qualified "
            "vehicle only when SDF and controller bytes are identical."
        ),
    )
    args = parser.parse_args()

    output_parent = args.output_root.resolve().parent
    output_parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="current-asset-resolution-", dir=output_parent) as temporary:
        store = AppStore(Path(temporary) / "store")
        try:
            AssetImportService(store).seed_bundled_sources(args.default_assets_root)
            map_record, vehicle_record, _ = resolve_bundled_pair(store, args.default_assets_root)
            if args.bind_qualified_vehicle:
                selected_vehicle = resolve_versioned_vehicle(vehicle_record)
                result = rebind_development_mission_input_to_qualified_vehicle(
                    args.source_development_input,
                    selected_vehicle,
                    args.output_root,
                )
            else:
                selected_map = resolve_versioned_map(map_record)
                result = rebind_development_mission_input_to_map(
                    args.source_development_input,
                    selected_map,
                    args.output_root,
                )
        finally:
            store.close()
    print(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
