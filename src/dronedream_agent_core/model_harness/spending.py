"""Optional shared API spending ceiling, reserved before each physical request.

Only numeric costs and response identities are stored, never prompts, images or
keys. Unmetered/failed requests retain their complete reservation. The supported
rate uses GPT-5.4's higher long-context tariff without cache discounts; it is a
conservative local allowance, not an account billing receipt.
"""

import json
import os
import re
import sqlite3
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

UNIT = 1_000_000_000  # Integer nanodollars, including half-microdollar token rates.
INPUT_RATE = 5_000
OUTPUT_RATE = 22_500


class SpendingError(RuntimeError):
    pass


def create_budget(path: Path, *, ceiling_usd: str, spent_usd: str) -> None:
    """Create an explicitly funded run ledger; never reset an existing budget."""
    ceiling, spent = (Decimal(value) * UNIT for value in (ceiling_usd, spent_usd))
    if not ceiling.is_finite() or not spent.is_finite() or not 0 <= spent < ceiling <= 1000 * UNIT:
        raise ValueError("MODEL_BUDGET_AMOUNT_INVALID")
    if ceiling != int(ceiling) or spent != int(spent):
        raise ValueError("MODEL_BUDGET_PRECISION_INVALID")
    with path.open("xb"):
        pass
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE budget (id INTEGER PRIMARY KEY CHECK(id=1),
                                 ceiling INTEGER, spent INTEGER);
            CREATE TABLE reservations (id TEXT PRIMARY KEY, cost INTEGER, input_bound INTEGER,
                                       output_bound INTEGER, settled INTEGER DEFAULT 0);
            CREATE TABLE responses (id TEXT PRIMARY KEY, context_bound INTEGER);
        """)
        db.execute("INSERT INTO budget VALUES (1, ?, ?)", (int(ceiling), int(spent)))


def _images(value):
    if isinstance(value, dict):
        return int(value.get("type") in {"input_image", "image_url"}) + sum(
            _images(v) for v in value.values())
    if isinstance(value, list):
        return sum(_images(v) for v in value)
    return 0


def _inline_images(request):
    """Exclude only inline image bodies in actual API media slots, never prompt text."""
    size = high = 0
    for field in ("input", "messages"):
        messages = request.get(field)
        if not isinstance(messages, list):
            continue
        for message in messages:
            if not isinstance(message, dict) or message.get("role") != "user":
                continue
            parts = message.get("content")
            if not isinstance(parts, list):
                continue
            for part in parts:
                if not isinstance(part, dict):
                    continue
                url = part.get("image_url")
                if field == "messages" and part.get("type") == "image_url":
                    url = url.get("url") if isinstance(url, dict) else None
                elif field != "input" or part.get("type") != "input_image":
                    continue
                if isinstance(url, str):
                    match = re.fullmatch(
                        r"data:image/(?:png|jpeg|webp);base64,([A-Za-z0-9+/]+={0,2})", url
                    )
                    if match:
                        size += match.end(1) - match.start(1)
                        # GPT-5.4 auto/high is bounded by 2500 patches. Only
                        # narrow the bound for recognized inline PNG parts.
                        detail = (part["image_url"] if field == "messages" else part).get(
                            "detail", "auto")
                        if (detail in ("auto", "high")
                                and url.startswith("data:image/png;base64,iVBORw0KGgo")):
                            high += 1
    return size, high


class SpendingReservation:
    def __init__(self, path, identifier):
        self.path, self.identifier = path, identifier

    def settle(self, response, *, chat=False):
        usage = getattr(response, "usage", None)
        incoming = getattr(usage, "prompt_tokens" if chat else "input_tokens", None)
        outgoing = getattr(usage, "completion_tokens" if chat else "output_tokens", None)
        if any(type(v) is not int or v < 0 for v in (incoming, outgoing)):
            return  # Unknown usage is never refunded or made available to another call.
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT cost,input_bound,output_bound,settled FROM reservations "
                             "WHERE id=?", (self.identifier,)).fetchone()
            if row is None or row[3]:
                raise SpendingError("MODEL_BUDGET_RESERVATION_INVALID")
            cost = incoming * INPUT_RATE + outgoing * OUTPUT_RATE
            if incoming > row[1] or outgoing > row[2] or cost > row[0]:
                # Preserve the full debit and close the ledger to further calls.
                db.execute("UPDATE budget SET spent=MAX(ceiling,spent+?) WHERE id=1",
                           (max(0, cost-row[0]),))
                db.commit()
                raise SpendingError("MODEL_BUDGET_BOUND_EXCEEDED")
            db.execute("UPDATE budget SET spent=spent-? WHERE id=1", (row[0]-cost,))
            db.execute("UPDATE reservations SET cost=?,settled=1 WHERE id=?",
                       (cost, self.identifier))
            response_id = getattr(response, "id", None)
            if not chat and isinstance(response_id, str) and response_id:
                db.execute("INSERT INTO responses VALUES (?, ?)",
                           (response_id, row[1]+row[2]))


def reserve_request(settings, request, *, schema=None):
    """Reserve a conservative bound for our text/image-only structured endpoint."""
    configured = os.environ.get("DRONEDREAM_API_BUDGET")
    if not configured:
        return None
    if (settings.name != "openai" or settings.model != "gpt-5.4"
            or settings.base_url not in (None, "https://api.openai.com/v1")):
        raise SpendingError("MODEL_BUDGET_PROVIDER_UNPRICED")
    request["service_tier"] = "default"  # Never inherit a more expensive priority tier.
    path = Path(configured)
    if not path.is_file():
        raise SpendingError("MODEL_BUDGET_NOT_INITIALIZED")
    output = request.get("max_output_tokens", request.get("max_completion_tokens"))
    if type(output) is not int or not 1 <= output <= 1152:
        raise SpendingError("MODEL_BUDGET_OUTPUT_UNBOUNDED")
    # GPT-5.4 bills image patches (at most 10,000 * 1.2), including for inline
    # images. Keep all JSON, schema and text bytes plus the protocol reserve.
    encoded = json.dumps([request, schema], ensure_ascii=False, allow_nan=False).encode("utf-8")
    transport, high = _inline_images(request)
    image_bound = 3_000 * high + 12_000 * (_images(request) - high)
    incoming = len(encoded) - transport + 16_384 + image_bound
    identifier = uuid4().hex
    with closing(sqlite3.connect(path, timeout=10)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        previous = request.get("previous_response_id")
        if previous:
            context = db.execute("SELECT context_bound FROM responses WHERE id=?",
                                 (previous,)).fetchone()
            if context is None:
                raise SpendingError("MODEL_BUDGET_CONTEXT_UNKNOWN")
            incoming += context[0]
        cost = incoming * INPUT_RATE + output * OUTPUT_RATE
        changed = db.execute("UPDATE budget SET spent=spent+? WHERE id=1 AND spent+?<=ceiling",
                             (cost, cost)).rowcount
        if changed != 1:
            raise SpendingError("MODEL_BUDGET_EXHAUSTED")
        db.execute("INSERT INTO reservations(id,cost,input_bound,output_bound) VALUES (?,?,?,?)",
                   (identifier, cost, incoming, output))
    return SpendingReservation(path, identifier)
