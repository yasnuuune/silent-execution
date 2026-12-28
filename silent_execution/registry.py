"""In-memory registry of the fictional files.

No file on disk is opened, modified or encrypted: "blocking" a file only means
changing a word in a dictionary.
"""

from dataclasses import dataclass

AVAILABLE = "available"
BLOCKED = "blocked"
STATES = (AVAILABLE, BLOCKED)

SUCCESS = "success"
NO_EFFECT = "no effect"
UNKNOWN = "unknown"


@dataclass(frozen=True)
class FictionalFile:
    id: str
    name: str
    initial_state: str = AVAILABLE
    decoy: bool = False


@dataclass(frozen=True)
class Transition:
    """What an attempt actually produced."""

    before: str | None
    after: str | None
    result: str


class Registry:
    def __init__(self, files: list[FictionalFile]):
        self.files = {f.id: f for f in files}
        self._states = {f.id: f.initial_state for f in files}

    def block(self, file_id: str) -> Transition:
        return self._change(file_id, BLOCKED)

    def restore(self, file_id: str) -> Transition:
        file = self.files.get(file_id)
        return self._change(file_id, file.initial_state if file else None)

    def state(self, file_id: str) -> str | None:
        return self._states.get(file_id)

    def states(self) -> dict[str, str]:
        return dict(self._states)

    def blocked_count(self) -> int:
        """Counts distinct files, never attempts."""
        return sum(state == BLOCKED for state in self._states.values())

    def _change(self, file_id: str, new_state: str | None) -> Transition:
        before = self._states.get(file_id)
        if before is None:
            return Transition(None, None, UNKNOWN)
        if before == new_state:
            return Transition(before, before, NO_EFFECT)
        self._states[file_id] = new_state
        return Transition(before, new_state, SUCCESS)
