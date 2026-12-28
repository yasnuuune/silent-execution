"""Detection rules applied to the journal events, in order of arrival."""

from collections import deque
from dataclasses import dataclass

from .behavior import Behavior, Model, load_model
from .registry import SUCCESS
from .scenario import Scenario


@dataclass(frozen=True)
class Alert:
    rule: str
    message: str
    isolate: bool
    evidence: list[str]


class Detector:
    """Simple detector: three rules, each of which fires only once.

    DECOY    an attempt targets a trap file that nobody has a reason to open.
    BURST    too many distinct files change state within a short window.
    PROFILE  credentials and cookies are read in quick succession.

    PROFILE raises an alert without isolating: a legitimate browser reads this data too,
    so cutting off the machine on this sign alone would cause false alarms.
    """

    def __init__(self, scenario: Scenario):
        self.burst_threshold = scenario.burst_threshold
        self.window_s = scenario.window_s
        self.decoys = {f.id for f in scenario.files if f.decoy}
        self._blocks: deque[dict] = deque()
        self._reads: dict[str, dict] = {}
        self._fired: set[str] = set()

    def observe(self, event: dict) -> list[Alert]:
        alerts = [a for a in self._examine(event) if a and a.rule not in self._fired]
        self._fired.update(a.rule for a in alerts)
        return alerts

    def _examine(self, event: dict) -> list[Alert | None]:
        if event["action"] == "block":
            return [self._decoy(event), self._burst(event)]
        if event["action"] == "read_profile":
            return [self._profile(event)]
        return []

    def _counts_in_burst(self, block: dict) -> bool:
        return True

    def _decoy(self, event: dict) -> Alert | None:
        if event["target"] not in self.decoys:
            return None
        return Alert(
            "DECOY",
            f"The decoy file {event['target']} was targeted.",
            True,
            [event["id"]],
        )

    def _burst(self, event: dict) -> Alert | None:
        # An attempt with no effect is not a lost file: it does not count.
        if event["result"] != SUCCESS:
            return None
        self._blocks.append(event)
        while event["t"] - self._blocks[0]["t"] > self.window_s:
            self._blocks.popleft()
        held = [e for e in self._blocks if self._counts_in_burst(e)]
        distinct = {e["target"] for e in held}
        if len(distinct) < self.burst_threshold:
            return None
        return Alert(
            "BURST",
            f"{len(distinct)} distinct files blocked within {self.window_s:g} s.",
            True,
            [e["id"] for e in held],
        )

    def _profile(self, event: dict) -> Alert | None:
        if event["result"] != SUCCESS:
            return None
        self._reads[event["target"]] = event
        sensitive = [self._reads.get("credentials"), self._reads.get("cookies")]
        if None in sensitive or abs(sensitive[0]["t"] - sensitive[1]["t"]) > self.window_s:
            return None
        return Alert(
            "PROFILE",
            "Credentials and cookies read in quick succession.",
            False,
            sorted(e["id"] for e in sensitive),
        )


class AdvancedDetector(Detector):
    """Also tracks what happens to files after they are blocked.

    A backup blocks each file for a moment, then releases it. Ransomware releases
    nothing. Two changes follow from this:

    BURST         ignores files already released, which avoids interrupting a backup.
    ACCUMULATION  spots files blocked for a long time and never released, which reveals
                  an attack too slow for the BURST rule.
    """

    def __init__(self, scenario: Scenario):
        super().__init__(scenario)
        self.accumulation_threshold = scenario.accumulation_threshold
        self.hold_s = scenario.hold_s
        self._held: dict[str, dict] = {}

    def _examine(self, event: dict) -> list[Alert | None]:
        if event["result"] == SUCCESS:
            if event["action"] == "block":
                self._held[event["target"]] = event
            elif event["action"] == "restore":
                self._held.pop(event["target"], None)
        candidates = super()._examine(event)
        if event["action"] == "block":
            candidates.append(self._accumulation(event))
        return candidates

    def _counts_in_burst(self, block: dict) -> bool:
        return self._held.get(block["target"]) is block

    def _accumulation(self, event: dict) -> Alert | None:
        old = [e for e in self._held.values() if event["t"] - e["t"] >= self.hold_s]
        if len(old) < self.accumulation_threshold:
            return None
        return Alert(
            "ACCUMULATION",
            f"{len(old)} files blocked for {self.hold_s:g} s or more and never released.",
            True,
            [e["id"] for e in old],
        )


class LearnedDetector(Detector):
    """Keeps the DECOY and PROFILE rules, but replaces BURST with a learned model."""

    def __init__(self, scenario: Scenario, model: Model | None = None):
        super().__init__(scenario)
        self.model = model or load_model()
        self.threshold = self.model.threshold if scenario.risk_threshold is None else scenario.risk_threshold
        self._tracker = Behavior(len(scenario.files))

    def _examine(self, event: dict) -> list[Alert | None]:
        self._tracker.record(event)
        if event["action"] == "block":
            return [self._decoy(event), self._risk(event)]
        return super()._examine(event)

    def _risk(self, event: dict) -> Alert | None:
        variables = self._tracker.measure(event["t"])
        probability = self.model.probability(variables)
        if probability < self.threshold:
            return None
        reasons = ", ".join(self.model.reasons(variables)) or "the overall behavior"
        return Alert("RISK", f"Estimated attack risk: {probability:.0%}. Mainly: {reasons}.", True, [event["id"]])


NONE, SIMPLE, ADVANCED, LEARNED = "none", "simple", "advanced", "learned"
DEFENSES: dict[str, type[Detector] | None] = {
    NONE: None,
    SIMPLE: Detector,
    ADVANCED: AdvancedDetector,
    LEARNED: LearnedDetector,
}
