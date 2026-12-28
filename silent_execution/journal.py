"""Timestamped journal whose events are chained with SHA-256 fingerprints.

Each event contains the fingerprint of the previous one. Editing, deleting or
moving a line therefore breaks the chain at that point.

The chain alone is not enough: anyone can recompute every fingerprint after a
change. The HMAC seal also depends on a secret key, which the forger does not
have.
"""

import csv
import hashlib
import hmac
import io
import json
from datetime import datetime, timedelta

ORIGIN = "0" * 64
COLUMNS = (
    "id", "time", "t", "actor", "action", "target", "result",
    "before", "after", "technique", "message", "fingerprint",
)


def fingerprint(event: dict) -> str:
    content = {key: value for key, value in event.items() if key != "fingerprint"}
    text = json.dumps(content, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def seal_journal(events: list[dict], key: bytes) -> str:
    """The last fingerprint sums up the whole chain, so sealing that one is enough."""
    return hmac.new(key, events[-1]["fingerprint"].encode("utf-8"), hashlib.sha256).hexdigest()


def seal_is_valid(events: list[dict], seal: str, key: bytes) -> bool:
    return hmac.compare_digest(seal_journal(events, key).encode(), seal.encode())


class Journal:
    def __init__(self, start: datetime):
        self.start = start
        self.events: list[dict] = []

    def add(
        self,
        t: float,
        actor: str,
        action: str,
        target: str,
        result: str,
        message: str,
        *,
        before: str | None = None,
        after: str | None = None,
        technique: str | None = None,
        details: dict | None = None,
    ) -> dict:
        event = {
            "id": f"E{len(self.events) + 1:04d}",
            "time": (self.start + timedelta(seconds=t)).isoformat(),
            "t": t,
            "actor": actor,
            "action": action,
            "target": target,
            "result": result,
            "before": before,
            "after": after,
            "technique": technique,
            "message": message,
            "details": details or {},
            "previous": self.events[-1]["fingerprint"] if self.events else ORIGIN,
        }
        event["fingerprint"] = fingerprint(event)
        self.events.append(event)
        return event


def to_json(events: list[dict], seal: str | None = None) -> str:
    document = {"seal": seal, "events": events}
    return json.dumps(document, ensure_ascii=False, indent=2) + "\n"


def to_csv(events: list[dict]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, COLUMNS, extrasaction="ignore", lineterminator="\n")
    writer.writeheader()
    for event in events:
        writer.writerow({key: _cell(value) for key, value in event.items()})
    return buffer.getvalue()


def _cell(value: object) -> object:
    # A scenario can come from someone else: a spreadsheet would run "=..." as a formula.
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    return value
