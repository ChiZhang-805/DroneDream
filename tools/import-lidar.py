"""Keep measured LAS points in a local metric grid, without inventing appearance.

Offline geometry preparation only. Requires laspy 2.7, numpy and pyproj in the
maps environment. Source LAS and acquisition receipts remain authoritative.
Grid north is not true ENU; NAVD88 is not WGS84 ellipsoidal height.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import laspy
import numpy as np
from pyproj import Transformer


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def measured_points(points):
    # LAS classes 7 and 18 are explicitly classified low/high noise. Missing
    # facade observations remain missing; no surface is inferred from these.
    return ~np.asarray(points.withheld, dtype=bool) & ~np.isin(
        np.asarray(points.classification), [7, 18]
    )


def import_lidar(source, output, name, receipt=None):
    source, output = Path(source), Path(output)
    classes = np.zeros(256, dtype=np.int64)
    retained_classes = np.zeros(256, dtype=np.int64)
    ground_heights = []
    with laspy.open(source) as reader:
        header = reader.header
        crs = header.parse_crs()
        if crs is None or not crs.is_compound or len(crs.axis_info) != 3:
            raise ValueError(
                "LAS must declare horizontal and vertical coordinate systems and units."
            )
        horizontal = crs.sub_crs_list[0]
        if not horizontal.is_projected or [a.direction for a in crs.axis_info] != [
            "east",
            "north",
            "up",
        ]:
            raise ValueError("This importer accepts projected easting/northing/up LAS coordinates.")
        metres = np.array([a.unit_conversion_factor for a in crs.axis_info])
        has_rgb = all(
            key in header.point_format.dimension_names for key in ("red", "green", "blue")
        )
        for points in reader.chunk_iterator(500_000):
            classification = np.asarray(points.classification)
            keep = measured_points(points)
            classes += np.bincount(classification, minlength=256)
            retained_classes += np.bincount(classification[keep], minlength=256)
            ground_heights.append(np.asarray(points.z)[keep & (classification == 2)])
    ground = np.concatenate(ground_heights)
    origin = (header.mins + header.maxs) / 2
    origin[2] = float(np.median(ground)) if ground.size else 0.0
    lon, lat = Transformer.from_crs(horizontal, horizontal.geodetic_crs, always_xy=True).transform(
        *origin[:2]
    )

    fields = [(axis, "<f4") for axis in ("x", "y", "z")]
    fields += [("intensity", "<u2"), ("classification", "u1"), ("return_number", "u1")]
    if has_rgb:
        fields += [(color, "<u2") for color in ("red", "green", "blue")]
    dtype = np.dtype(fields)
    count = int(retained_classes.sum())
    ply_header = [
        "ply",
        "format binary_little_endian 1.0",
        "comment measured geometry; local projected metres; no invented color",
        f"element vertex {count}",
    ]
    ply_type = {"f": "float", "u": "ushort"}
    for key, field in fields:
        scalar = np.dtype(field)
        kind = "uchar" if scalar.itemsize == 1 else ply_type[scalar.kind]
        ply_header.append(f"property {kind} {key}")
    output.mkdir(parents=True, exist_ok=True)
    target = output / "points.ply"
    temporary = target.with_suffix(".ply.part")
    low, high = np.full(3, np.inf), np.full(3, -np.inf)
    with temporary.open("wb") as stream, laspy.open(source) as reader:
        stream.write(("\n".join(ply_header + ["end_header"]) + "\n").encode("ascii"))
        for points in reader.chunk_iterator(500_000):
            keep = measured_points(points)
            xyz = (np.column_stack((points.x, points.y, points.z))[keep] - origin) * metres
            if not len(xyz):
                continue
            low, high = np.minimum(low, xyz.min(axis=0)), np.maximum(high, xyz.max(axis=0))
            packed = np.empty(len(xyz), dtype=dtype)
            for index, axis in enumerate(("x", "y", "z")):
                packed[axis] = xyz[:, index]
            for field, _ in fields[3:]:
                packed[field] = np.asarray(points[field])[keep]
            packed.tofile(stream)
    temporary.replace(target)
    manifest = {
        "name": name,
        "source": {
            "path": str(source.resolve()),
            "sha256": digest(source),
            "acquisition": receipt,
            "point_count": int(header.point_count),
        },
        "coordinate_frame": "local projected grid, x east, y north, z up",
        "source_crs_wkt": crs.to_wkt(),
        "origin_source_units": origin.tolist(),
        "origin_height_rule": "median retained class-2 ground"
        if ground.size
        else "source vertical datum zero",
        "source_unit_to_metre": metres.tolist(),
        "origin_geographic": {
            "longitude": lon,
            "latitude": lat,
            "crs": horizontal.geodetic_crs.to_string(),
        },
        "vertical_datum": crs.sub_crs_list[1].name,
        "point_count": count,
        "excluded_withheld_or_noise": int(classes.sum() - count),
        "source_class_counts": {str(i): int(v) for i, v in enumerate(classes) if v},
        "retained_class_counts": {str(i): int(v) for i, v in enumerate(retained_classes) if v},
        "bounds_local_m": [low.tolist(), high.tolist()] if count else None,
        "points": {"uri": target.name, "sha256": digest(target), "bytes": target.stat().st_size},
        "contains_source_rgb": has_rgb,
        "photographic_appearance": False,
        "flight_qualified": False,
        "remaining": [
            "calibrated facade photographs",
            "current site survey",
            "true ENU and flight-height alignment",
            "collision reconstruction and flight qualification",
        ],
    }
    (output / "source.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--name", required=True)
    parser.add_argument("--receipt", type=Path)
    args = parser.parse_args()
    receipt = json.loads(args.receipt.read_text(encoding="utf-8")) if args.receipt else None
    result = import_lidar(args.source, args.output, args.name, receipt)
    print(
        json.dumps(
            {
                key: result[key]
                for key in (
                    "name",
                    "point_count",
                    "excluded_withheld_or_noise",
                    "retained_class_counts",
                    "bounds_local_m",
                    "contains_source_rgb",
                    "points",
                )
            }
        )
    )


if __name__ == "__main__":
    main()
