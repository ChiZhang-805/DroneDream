"""Compare camera observations with geometry or motion, without writing control state."""

import argparse
import json
from pathlib import Path

from dronedream_agent_core.localization.accuracy import compare_geometry_truth
from dronedream_agent_core.localization.alignment import analyze_geometry_capture
from dronedream_agent_core.localization.motion import compare_moving_fixture


def geometry(args, parser):
    if bool(args.truth_capture) != bool(args.sensor_frames) or (
        args.truth_capture and not (args.fit_translation or args.fit_joint_pose)
    ):
        parser.error(
            "truth comparison requires --truth-capture, --sensor-frames "
            "and one explicit fitting mode"
        )
    report = analyze_geometry_capture(
        args.capture,
        args.semantic,
        fit_translation=args.fit_translation,
        check_perturbations=args.check_perturbations,
        fit_joint_pose=args.fit_joint_pose,
        optical_world=args.optical_world,
        expected_world_sha256=args.world_sha256,
        render_receipt=args.render_receipt,
    )
    if args.truth_capture:
        report["independent_truth_comparison"] = compare_geometry_truth(
            args.capture, report, args.truth_capture, args.sensor_frames
        )
    return report


def motion(args, parser):
    if args.temporal_pose and not args.joint_pose:
        parser.error("--temporal-pose requires --joint-pose")
    return compare_moving_fixture(
        args.capture,
        args.semantic,
        allow_incomplete_capture=args.allow_incomplete_capture,
        joint_pose=args.joint_pose,
        optical_world=args.optical_world,
        temporal_pose=args.temporal_pose,
    )


def main(argv=None) -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    modes = cli.add_subparsers(required=True)
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("capture", type=Path)
    shared.add_argument("semantic", type=Path)
    shared.add_argument("output", type=Path)
    shared.add_argument(
        "--optical-world", type=Path, help="Source SDF visuals, not collision metadata"
    )

    parser = modes.add_parser("geometry", parents=[shared], help="Compare measured map rays")
    parser.set_defaults(analyze=geometry)
    parser.add_argument(
        "--world-sha256", help="World digest from the preserved capture preparation receipt"
    )
    parser.add_argument(
        "--render-receipt",
        type=Path,
        help="Captured resource hashes; required for mesh-dependent worlds",
    )
    solver = parser.add_mutually_exclusive_group()
    solver.add_argument(
        "--fit-translation",
        action="store_true",
        help="Compute conditional translation candidates; do not apply to control",
    )
    solver.add_argument(
        "--fit-joint-pose",
        action="store_true",
        help="Joint position/attitude candidates; no native state writeback",
    )
    parser.add_argument(
        "--check-perturbations",
        action="store_true",
        help="Test six same-frame 4 cm shifts; not independent flight accuracy",
    )
    parser.add_argument(
        "--truth-capture",
        type=Path,
        help="Independent timestamped witness; used only AFTER all fitting",
    )
    parser.add_argument(
        "--sensor-frames",
        type=Path,
        help="SDF-resolved collision-centre/camera frame receipt for that witness",
    )

    parser = modes.add_parser("motion", parents=[shared], help="Compare moving camera pixels")
    parser.set_defaults(analyze=motion)
    parser.add_argument(
        "--allow-incomplete-capture",
        action="store_true",
        help="Analyze preserved partial evidence without claiming capture passed",
    )
    parser.add_argument(
        "--joint-pose",
        action="store_true",
        help="Evaluate joint position/attitude instead of fixed-attitude baseline",
    )
    parser.add_argument(
        "--temporal-pose",
        action="store_true",
        help="Carry correction using measured motion, requires --joint-pose",
    )

    args = cli.parse_args(argv)
    report = args.analyze(args, cli)
    rendered = json.dumps(report, indent=2, allow_nan=False)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as handle:
        handle.write(rendered + "\n")
    summary = {
        key: value
        for key, value in report.items()
        if key not in ("frames", "independent_truth_comparison")
    }
    if "independent_truth_comparison" in report:
        summary["independent_truth_comparison"] = {
            k: v for k, v in report["independent_truth_comparison"].items() if k != "frames"
        }
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
