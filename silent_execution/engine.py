"""Replay engine: applies the steps of a scenario and writes the journal."""

from dataclasses import dataclass
from datetime import datetime

from .detection import DEFENSES, NONE, Detector
from .journal import Journal
from .registry import BLOCKED, SUCCESS, Registry
from .scenario import ALL, LEGITIMATE, Scenario, Step

DENIED = "denied"
MISSING = "missing"

# MITRE ATT&CK techniques that each fictional action represents.
TECHNIQUES = {
    "launch": "T1204.002",
    "credentials": "T1555.003",
    "cookies": "T1539",
    "history": "T1217",
    "block": "T1486",
}


@dataclass(frozen=True)
class Replay:
    events: list[dict]
    counters: dict


def simulate(scenario: Scenario, *, defense: str = NONE, start: datetime | None = None,
            detector: Detector | None = None) -> Replay:
    """Replays the scenario with one of the defenses in DEFENSES.

    "detector" replaces the one of the defense: training uses it to try out a model.

    Same scenario, same defense, same start: same journal.
    """
    if detector is None and DEFENSES[defense]:
        detector = DEFENSES[defense](scenario)
    start = start or datetime.now().astimezone().replace(microsecond=0)
    return _Simulation(scenario, defense, start, detector).run()


class _Simulation:
    def __init__(self, scenario: Scenario, defense: str, start: datetime, detector: Detector | None):
        self.scenario = scenario
        self.registry = Registry(scenario.files)
        self.journal = Journal(start)
        self.defense = defense
        self.detector = detector
        self.legitimate = scenario.kind == LEGITIMATE
        self.program = "backup" if self.legitimate else "calculator"
        self.isolated = False
        self.entries_read: dict[str, int | None] = {}
        self.attempts = 0
        self.actual_blocks = 0
        self.peak = self.registry.blocked_count()

    def run(self) -> Replay:
        initial = self.registry.blocked_count()
        total = len(self.scenario.files)
        self.journal.add(
            0, "system", "start", self.scenario.id, SUCCESS,
            f"Simulation started. Available: {total - initial}, blocked: {initial}.",
            technique=self._technique("launch"),
            details={"states": self.registry.states(), "defense": self.defense},
        )

        for step in self.scenario.steps:
            if step.action == "read_profile":
                for category in step.categories:
                    self._read(step.t, category)
            else:
                for target in self._targets(step):
                    if step.action == "block":
                        self._block(step.t, target)
                    else:
                        self._restore(step.t, target)

        final = self.registry.blocked_count()
        counters = {
            "files": total,
            "blocked_before": initial,
            "blocked_peak": self.peak,
            "blocked_after": final,
            "attempts": self.attempts,
            "actual_blocks": self.actual_blocks,
            "entries_read": self.entries_read,
        }
        self.journal.add(
            self.scenario.steps[-1].t, "system", "end", self.scenario.id, SUCCESS,
            f"End of the replay. Available: {total - final}, blocked: {final}.",
            details={"states": self.registry.states(), "counters": counters},
        )
        return Replay(self.journal.events, counters)

    def _technique(self, key: str) -> str | None:
        # Legitimate activity is not an attack technique.
        return None if self.legitimate else TECHNIQUES[key]

    def _targets(self, step: Step) -> list[str]:
        return list(self.registry.files) if step.target == ALL else [step.target]

    def _read(self, t: float, category: str) -> None:
        entries = self.scenario.profile.get(category)
        if self.isolated:
            result, count, message = DENIED, 0, f"Reading \"{category}\" was denied: machine isolated."
        elif entries is None:
            result, count, message = MISSING, 0, f"Category \"{category}\" is missing from the profile."
        else:
            result, count = SUCCESS, len(entries)
            message = f"Category \"{category}\" was read. Fictional entries: {count}."

        if result == MISSING:
            self.entries_read.setdefault(category, None)
        else:
            self.entries_read[category] = (self.entries_read.get(category) or 0) + count
        # The journal keeps the number of entries, never their content.
        self._watch(self.journal.add(
            t, self.program, "read_profile", category, result, message,
            technique=self._technique(category), details={"entries": count},
        ))

    def _block(self, t: float, target: str) -> None:
        self.attempts += 1
        if self.isolated:
            state = self.registry.state(target)
            before, after, result = state, state, DENIED
            message = f"Blocking {target} was denied: machine isolated."
        else:
            transition = self.registry.block(target)
            before, after, result = transition.before, transition.after, transition.result
            message = {
                SUCCESS: f"{target} goes from \"{before}\" to \"{after}\".",
            }.get(result) or (
                f"{target} was already blocked, nothing changed." if before == BLOCKED
                else f"{target} does not exist in the registry."
            )
        self.actual_blocks += result == SUCCESS
        self.peak = max(self.peak, self.registry.blocked_count())
        self._watch(self.journal.add(
            t, self.program, "block", target, result, message,
            before=before, after=after, technique=self._technique("block"),
        ))

    def _restore(self, t: float, target: str) -> None:
        transition = self.registry.restore(target)
        if transition.before is None:
            message = f"{target} does not exist in the registry."
        elif transition.result == SUCCESS:
            message = f"{target} returns to its initial state, \"{transition.after}\"."
        else:
            message = f"{target} was already in its initial state."
        self._watch(self.journal.add(
            t, self.program if self.legitimate else "defense", "restore", target,
            transition.result, message, before=transition.before, after=transition.after,
        ))

    def _watch(self, event: dict) -> None:
        if self.detector is None or self.isolated:
            return
        alerts = self.detector.observe(event)
        for alert in alerts:
            self.journal.add(
                event["t"], "defense", "alert", alert.rule, SUCCESS, alert.message,
                details={"evidence": alert.evidence},
            )
        if any(alert.isolate for alert in alerts):
            self.isolated = True
            self.journal.add(
                event["t"], "defense", "isolate", "fake machine", SUCCESS,
                "Fake machine isolated: further attempts are denied.",
            )
