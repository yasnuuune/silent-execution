"""Two forgers, to show what each protection of the journal stops."""

from copy import deepcopy

from .journal import ORIGIN, fingerprint


class ForgeryImpossible(ValueError):
    """The journal contains nothing to hide."""


def beginner(events: list[dict]) -> tuple[list[dict], str]:
    """Rewrites one line without touching the fingerprints."""
    forged = deepcopy(events)
    victim = _first_block(forged)
    victim.update(result="no effect", after=victim["before"])
    return forged, f"{victim['id']} was rewritten to hide the blocking of {victim['target']}."


def expert(events: list[dict]) -> tuple[list[dict], str]:
    """Erases every trace of a file, fixes the counters and recomputes the chain.

    The result is perfectly consistent: without a secret key, nothing gives it away.
    """
    target = _first_block(events)["target"]
    forged = [
        e for e in deepcopy(events)
        if not (e["action"] in ("block", "restore") and e["target"] == target)
    ]
    blocks = [e for e in forged if e["action"] == "block"]
    forged[-1]["details"]["counters"].update(
        attempts=len(blocks),
        actual_blocks=sum(e["before"] != e["after"] for e in blocks),
        blocked_peak=_peak(forged),
    )
    previous = ORIGIN
    for index, event in enumerate(forged, 1):
        event["id"] = f"E{index:04d}"
        event["previous"] = previous
        previous = event["fingerprint"] = fingerprint(event)
    return forged, f"Every trace of {target} was erased, then each fingerprint was recomputed."


def _first_block(events: list[dict]) -> dict:
    for event in events:
        if event["action"] == "block" and event["result"] == "success":
            return event
    raise ForgeryImpossible("This journal contains no successful block to hide.")


def _peak(events: list[dict]) -> int:
    blocked = {f for f, state in events[0]["details"]["states"].items() if state == "blocked"}
    peak = len(blocked)
    for e in events:
        if e["action"] in ("block", "restore") and e["after"] is not None:
            (blocked.add if e["after"] == "blocked" else blocked.discard)(e["target"])
            peak = max(peak, len(blocked))
    return peak
