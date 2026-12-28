"""Learned defense: describes a behavior with five numbers and computes a risk.

The model is a logistic regression. Each number is multiplied by a learned weight,
everything is added up, then converted into a probability between 0 and 1. This is
less powerful than a neural network, but every decision can be explained.
"""

import json
import math
from collections import deque
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from .registry import SUCCESS

MODEL_FILE = Path(__file__).parent / "model.json"
WINDOW_S = 10

VARIABLES = {
    "held": "files blocked right now",
    "speed": "files blocked within 10 s",
    "released": "share of files released",
    "age": "how long files have been blocked",
    "spread": "share of all files already affected",
}


class Behavior:
    """Summarizes what has happened so far. Never looks at future events."""

    def __init__(self, file_count: int):
        self.file_count = file_count
        self._since: dict[str, float] = {}
        self._affected: set[str] = set()
        self._recent: deque[tuple[float, str]] = deque()
        self._blocks = 0
        self._releases = 0

    def record(self, event: dict) -> None:
        if event["result"] != SUCCESS:
            return
        t, target = event["t"], event["target"]
        if event["action"] == "block":
            self._blocks += 1
            self._since[target] = t
            self._affected.add(target)
            self._recent.append((t, target))
        elif event["action"] == "restore" and self._since.pop(target, None) is not None:
            self._releases += 1

    def measure(self, t: float) -> dict[str, float]:
        """The five variables, scaled to roughly 0 to 1."""
        while self._recent and t - self._recent[0][0] > WINDOW_S:
            self._recent.popleft()
        durations = [t - start for start in self._since.values()]
        average = sum(durations) / len(durations) if durations else 0
        return {
            "held": len(self._since) / 10,
            "speed": len({target for _, target in self._recent}) / 10,
            "released": self._releases / self._blocks if self._blocks else 0,
            "age": min(1.0, math.log1p(average) / math.log1p(300)),
            "spread": len(self._affected) / self.file_count,
        }


@dataclass(frozen=True)
class Model:
    weights: dict[str, float]
    bias: float
    threshold: float

    def probability(self, variables: dict[str, float]) -> float:
        return sigmoid(self.bias + sum(self.weights[name] * variables[name] for name in VARIABLES))

    def reasons(self, variables: dict[str, float], count: int = 2) -> list[str]:
        """The variables that raised the risk the most."""
        contributions = {name: self.weights[name] * variables[name] for name in VARIABLES}
        top = sorted(contributions, key=contributions.get, reverse=True)[:count]
        return [VARIABLES[name] for name in top if contributions[name] > 0]


@cache
def load_model() -> Model:
    data = json.loads(MODEL_FILE.read_text(encoding="utf-8"))
    return Model(data["weights"], data["bias"], data["threshold"])


def sigmoid(z: float) -> float:
    return 1 / (1 + math.exp(-max(-60.0, min(60.0, z))))
