"""Offline pricing checks. All amounts and timestamps are fictitious."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from runpy import run_path

import pytest

estimate = run_path(str(Path(__file__).parents[2] / "training/cloud/compute.py"))["estimate"]


def test_offer_scope_expiry_and_shared_balance():
    now = datetime(2030, 1, 1, tzinfo=UTC)
    valid = (now + timedelta(days=4)).isoformat()
    quote = dict(
        project="dronedream",
        currency="USD",
        sku="g2-standard-8-spot",
        region="us-central1",
        checked=now.isoformat(),
        all_costs_covered=True,
        other_usage_bounded=True,
        previous_charge="1.10",
        previous_offset="1.10",
        previous_net=0,
        credits=[
            dict(name="welcome", expires=valid, remaining=160, covers_sku=True),
            dict(name="developer", expires=valid, remaining=100, covers_sku=False),
        ],
        max_hourly=".555",
        other_costs="0.01",
        shared_reserve=8,
        pending=1,
    )
    plan = estimate(quote, now, 3600)
    assert plan["sku"] == "g2-standard-8-spot"
    assert plan["estimated_ceiling_usd"] == "0.57"
    assert plan["instance_termination_action"] == "DELETE"
    assert plan["boot_disk_auto_delete"] and not plan["automatic_restart"]
    assert plan["max_run_duration"] == "3600s"
    large = {**quote, "credits": [{**quote["credits"][0], "remaining": 300}, quote["credits"][1]]}
    assert estimate(large, now, 3600)["available_usd"] == "141.0"
    both = [{**entry, "covers_sku": True} for entry in large["credits"]]
    assert estimate({**large, "credits": both}, now, 3600)["available_usd"] == "41.0"
    for balance in (50, 59, 59.56, 101):
        with pytest.raises(ValueError):
            estimate({**large, "credits": [both[0], {**both[1], "remaining": balance}]}, now, 3600)
    with pytest.raises(ValueError):
        estimate({**large, "other_costs": 141}, now, 3600)
    for change in (
        dict(project="mylaptop"),
        dict(sku="g2-standard-8"),
        dict(previous_net=".01"),
        dict(previous_offset=1),
        dict(shared_reserve=9),
        dict(credits=[quote["credits"][0]] * 2),
        dict(other_usage_bounded=False),
        dict(pending=-1),
        dict(max_hourly="NaN"),
        dict(all_costs_covered=False),
    ):
        with pytest.raises(ValueError):
            estimate({**quote, **change}, now, 3600)
    with pytest.raises(ValueError):
        estimate(quote, now + timedelta(hours=2), 3600)
    quote["credits"][0]["expires"] = (now + timedelta(minutes=8)).isoformat()
    with pytest.raises(ValueError):
        estimate(quote, now, 3600)
    quote["credits"][1]["covers_sku"] = True
    assert estimate(quote, now, 60)["estimated_ceiling_usd"] == "0.02"
    for change in (dict(remaining=150), dict(covers_sku=None), dict(expires="2030-01-03")):
        offers = [{**quote["credits"][0], **change}, quote["credits"][1]]
        with pytest.raises(ValueError):
            estimate({**quote, "credits": offers}, now, 60)
