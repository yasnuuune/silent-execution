"""Independent auditor.

It knows neither the engine nor the registry. It rebuilds the incident from the
journal alone, then compares what it finds with what the journal claims.
"""

from .journal import ORIGIN, fingerprint, seal_is_valid

_FIELDS = ("id", "t", "action", "target", "result", "fingerprint", "previous")


class JournalError(ValueError):
    """The document provided is not a Silent Execution journal."""


def audit_journal(
    events: object,
    claim: int | None = None,
    *,
    seal: str | None = None,
    key: bytes | None = None,
) -> dict:
    """Checks a journal and, if given, the claim
    "N files were made unavailable".

    The seal is only checked when a key is provided.
    """
    _check_format(events)
    anomalies = _check_chain(events)

    initial = dict(events[0]["details"].get("states") or {})
    states = dict(initial)
    attempts: list[str] = []
    changes: dict[str, list[str]] = {}
    restorations: list[str] = []
    blocked = {target for target, state in states.items() if state == "blocked"}
    peak = len(blocked)

    for event in events:
        if event["action"] not in ("block", "restore"):
            continue
        target, before, after = event["target"], event.get("before"), event.get("after")
        if before != states.get(target):
            anomalies.append(
                f"{event['id']} says {target} was \"{before}\", but it was \"{states.get(target)}\"."
            )
        if (before != after) != (event["result"] == "success"):
            anomalies.append(f"{event['id']}: the result does not match the states before and after.")

        if event["action"] == "block":
            attempts.append(event["id"])
            if before != after:
                changes.setdefault(target, []).append(event["id"])
        elif before != after:
            restorations.append(event["id"])

        if target in states:
            states[target] = after
            (blocked.add if after == "blocked" else blocked.discard)(target)
        peak = max(peak, len(blocked))

    end = events[-1]
    if end["action"] != "end":
        anomalies.append("The journal is incomplete: the end event is missing.")
    else:
        if end["details"].get("states") != states:
            anomalies.append("The final state in the journal differs from the rebuilt state.")
        claimed = end["details"].get("counters")
        claimed = claimed if isinstance(claimed, dict) else {}
        rebuilt = {
            "attempts": len(attempts),
            "actual_blocks": sum(map(len, changes.values())),
            "blocked_peak": peak,
            "blocked_after": len(blocked),
        }
        for name, value in rebuilt.items():
            if claimed.get(name) != value:
                anomalies.append(f"Counter \"{name}\": {claimed.get(name)} in the journal, {value} rebuilt.")

    seal_status = "not checked"
    if key is not None and not isinstance(seal, str):
        seal_status = "absent"
        anomalies.append("The seal is missing: the origin of the journal is not proven.")
    elif key is not None:
        seal_status = "valid" if seal_is_valid(events, seal, key) else "invalid"
        if seal_status == "invalid":
            anomalies.append("The seal does not match: the journal was modified, or sealed with another key.")

    report = {
        "intact": not anomalies,
        "seal": seal_status,
        "anomalies": anomalies,
        "attempts": len(attempts),
        "files_affected": len(changes),
        "peak": peak,
        "blocked_after": len(blocked),
        "initial_state_restored": states == initial,
        "block_evidence": changes,
        "restore_evidence": restorations,
        "attempt_ids": attempts,
    }
    if claim is not None:
        report["claim"] = _judge(claim, report)
    return report


def open_document(document: object) -> tuple[object, str | None]:
    """Splits an exported journal into its events and its seal."""
    if not isinstance(document, dict):
        raise JournalError("This file is not a journal exported by Silent Execution.")
    return document.get("events"), document.get("seal")


def _judge(claim: int, report: dict) -> dict:
    actual = report["files_affected"]
    evidence = [ids[0] for ids in report["block_evidence"].values()]
    if report["anomalies"]:
        return {
            "verdict": "undetermined",
            "explanation": "The journal has anomalies, so it cannot be used as evidence.",
            "evidence": [],
        }
    finding = (
        f"Attempts in the journal: {report['attempts']}. "
        f"Distinct files that actually changed state: {actual}."
    )
    if claim == actual:
        return {
            "verdict": "confirmed",
            "explanation": finding,
            "evidence": evidence,
        }
    if claim == report["attempts"]:
        finding += " The claim counts attempts instead of files."
    return {"verdict": "refuted", "explanation": finding, "evidence": evidence}


def _check_format(events: object) -> None:
    valid = isinstance(events, list) and events and all(
        isinstance(e, dict)
        and all(field in e for field in _FIELDS)
        and isinstance(e.get("details"), dict)
        and isinstance(e["target"], str)
        and isinstance(e["fingerprint"], str)
        for e in events
    )
    if not valid or not isinstance(events[0]["details"].get("states"), dict):
        raise JournalError("This file is not a journal exported by Silent Execution.")


def _check_chain(events: list[dict]) -> list[str]:
    anomalies = []
    previous = ORIGIN
    for event in events:
        if event["previous"] != previous:
            anomalies.append(f"{event['id']}: an earlier event was removed, added or moved.")
        if fingerprint(event) != event["fingerprint"]:
            anomalies.append(f"{event['id']}: the content was modified after it was recorded.")
        previous = event["fingerprint"]
    return anomalies
