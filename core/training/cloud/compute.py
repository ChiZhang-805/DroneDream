"""Bound one offline trainer or price one Spot allocation. Never provision a VM.

A quote is a manual billing snapshot in USD, not a cloud spending cap. Never
derive spendable credit from a promotion's face value or a budget notification.
"""

import argparse
import json
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from decimal import ROUND_CEILING, Decimal
from pathlib import Path


def amount(value):
    number = Decimal(str(value))
    if not number.is_finite() or number < 0:
        raise ValueError("Missing or invalid USD amount")
    return number


def estimate(quote, now, seconds):
    """Bound a single job from reconciled, eligible credits including shared usage."""
    if not 60 <= seconds <= 3600:
        raise ValueError("Price one allocation of 1 to 60 minutes")
    if (
        quote["project"] != "dronedream"
        or quote["currency"] != "USD"
        or quote["sku"] not in ("g2-standard-4-spot", "g2-standard-8-spot")
        or quote["region"] != "us-central1"
    ):
        raise ValueError("Quote scope mismatch")
    if not timedelta() <= now - datetime.fromisoformat(quote["checked"]) <= timedelta(hours=1):
        raise ValueError("Refresh billing information")
    if quote["all_costs_covered"] is not True or quote["other_usage_bounded"] is not True:
        raise ValueError("Unconfirmed ancillary charges, taxes or shared usage")
    if (
        amount(quote["previous_charge"]) <= 0
        or amount(quote["previous_net"]) != 0
        or amount(quote["previous_offset"]) != amount(quote["previous_charge"])
    ):
        raise ValueError("Prior charge not fully reconciled against credits")
    valid_until = now + timedelta(seconds=seconds, hours=24)
    # A refreshed balance must not reset the user's cumulative half-credit
    # limit. Keep each promotion separate, including overlapping SKU grants
    # where we cannot direct which credit Google will consume first.
    allowances = []
    covered_for_run = False
    grants = {"welcome": Decimal("300"), "developer": Decimal("100")}
    seen = set()
    for offer in quote["credits"]:
        key = offer["name"]
        if key not in ("welcome", "developer") or key in seen:
            raise ValueError("Unknown or duplicated offer")
        seen.add(key)
        remaining = amount(offer["remaining"])
        if remaining > grants[key]:
            raise ValueError("Balance exceeds the original grant")
        if type(offer["covers_sku"]) is not bool:
            raise ValueError("Verify eligibility for each promotion")
        expiry = datetime.fromisoformat(offer["expires"])
        if expiry.tzinfo is None:
            raise ValueError("Promotion expiry must include a time zone")
        # A soon-expiring offer can still be debited before a longer-lived one.
        # It constrains spend even though it cannot guarantee coverage by itself.
        if offer["covers_sku"] and expiry > now:
            allowances.append(remaining - grants[key] * Decimal(".5"))
            covered_for_run |= expiry > valid_until
    if len(seen) != 2 or not covered_for_run:
        raise ValueError("Reconcile both promotions and confirm coverage for the entire run")
    hourly = amount(quote["max_hourly"])
    if not hourly:
        raise ValueError("Missing rate ceiling")
    cost = (hourly * seconds / 3600 + amount(quote["other_costs"])).quantize(
        Decimal(".01"), rounding=ROUND_CEILING
    )
    available = (min(allowances, default=Decimal(0)) - amount(quote["pending"])
                 - amount(quote["shared_reserve"]))
    if cost > available:
        raise ValueError("Insufficient confirmed credit after reserves")
    return {
        "sku": quote["sku"],
        "estimated_ceiling_usd": str(cost),
        "available_usd": str(available),
        "max_run_duration": f"{seconds}s",
        "instance_termination_action": "DELETE",
        "boot_disk_auto_delete": True,
        "automatic_restart": False,
    }


def monitor(program, args, seconds):
    """Run one trainer on this host only. Never retry or overwrite a previous run."""
    import torch

    if not torch.cuda.is_available():
        raise RuntimeError("CUDA unavailable")
    probe = [
        "nvidia-smi",
        "--query-gpu=utilization.gpu,memory.used",
        "--format=csv,noheader,nounits",
    ]
    subprocess.run(probe, check=True, timeout=5, capture_output=True)
    start = time.monotonic()
    process = subprocess.Popen([sys.executable, "-B", "-u", str(program), *args])
    try:
        while process.poll() is None:
            remaining = seconds - (time.monotonic() - start)
            if remaining <= 0:
                raise TimeoutError("Training time allowance reached. Resume from last checkpoint.")
            try:
                return process.wait(timeout=min(remaining, 30))
            except subprocess.TimeoutExpired:
                if remaining > 35:
                    stats = subprocess.check_output(probe, timeout=4, text=True).strip()
                    print("GPU load (%), memory (MiB):", stats, flush=True)
        return process.returncode
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        print("Elapsed seconds", round(time.monotonic() - start, 2), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", required=True, type=int)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--quote", type=Path, help="Price only. No cloud requests.")
    group.add_argument("--local", choices=["surface", "guidance"])
    parser.add_argument("arguments", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if args.quote:
        if args.arguments:
            parser.error("Cannot combine pricing with training")
        info = json.loads(args.quote.read_text(encoding="utf8"), parse_float=Decimal)
        print(json.dumps(estimate(info, datetime.now(UTC), args.seconds)))
    else:
        if not 1 <= args.seconds <= 86400 or not args.arguments:
            parser.error("Pass a time limit of 1 to 86400 seconds and a trainer output")
        root = Path(__file__).resolve().parents[3]
        trainer = (
            root / "tools/maps/surface.py"
            if args.local == "surface"
            else root / "core/training/control/guidance.py"
        )
        sys.exit(monitor(trainer, args.arguments, args.seconds))
