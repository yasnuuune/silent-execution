"""Benchmark: measures the defenses on hundreds of randomly drawn scenarios.

A good defense stops attacks without interrupting legitimate activity. Both must be
measured together: isolating everyone would give a 100% detection rate.
"""

import math
import random
from dataclasses import dataclass, replace
from statistics import mean

from .behavior import VARIABLES, Model, load_model
from .detection import ADVANCED, LEARNED, SIMPLE, LearnedDetector
from .engine import simulate
from .registry import SUCCESS, FictionalFile
from .scenario import ATTACK, LEGITIMATE, Scenario, Step

THRESHOLDS = range(2, 9)
DEFAULT_THRESHOLD = 3
RISK_THRESHOLDS = (0.5, 0.6, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95, 0.98)
# Reserved: the benchmark must never grade the model on the scenarios it learned from.
TRAINING_SEED, VALIDATION_SEED = 1_000_001, 1_000_002
MIN_COUNT, MAX_COUNT = 50, 1000


@dataclass(frozen=True)
class Trial:
    family: str
    scenario: Scenario


def _flash_attack(rng: random.Random, files: list[str]) -> list[Step]:
    return _block_without_release(rng, files, lambda: rng.uniform(0.3, 2))


def _slow_attack(rng: random.Random, files: list[str]) -> list[Step]:
    return _block_without_release(rng, files, lambda: rng.uniform(8, 40))


def _irregular_attack(rng: random.Random, files: list[str]) -> list[Step]:
    return _block_without_release(rng, files, lambda: rng.choice((rng.uniform(0.3, 2), rng.uniform(15, 60))))


def _sequential_backup(rng: random.Random, files: list[str]) -> list[Step]:
    """One file at a time, released before moving on to the next."""
    t, steps = 0.0, []
    for file in files:
        duration = rng.uniform(0.2, 3)
        steps += [Step(t, "block", file), Step(t + duration, "restore", file)]
        t += duration + rng.uniform(0.1, 1)
    return steps


def _parallel_backup(rng: random.Random, files: list[str]) -> list[Step]:
    """Several files held at the same time, in batches."""
    t, steps, batch = 0.0, [], rng.randint(2, 5)
    for start in range(0, len(files), batch):
        ends = []
        for file in files[start:start + batch]:
            ends.append(t + rng.uniform(1, 12))
            steps += [Step(t, "block", file), Step(ends[-1], "restore", file)]
        t = max(ends) + rng.uniform(0.1, 1)
    return steps


def _office_work(rng: random.Random, files: list[str]) -> list[Step]:
    """Someone keeps a few documents open for several minutes."""
    steps = []
    for file in rng.sample(files, rng.randint(1, 5)):
        t = rng.uniform(0, 300)
        steps += [Step(t, "block", file), Step(t + rng.uniform(30, 600), "restore", file)]
    return steps


def _disguised_attack(rng: random.Random, files: list[str]) -> list[Step]:
    """Imitates a backup: between two real blocks, it blocks and releases bait files."""
    baits, victims = files[:2], files[2:]
    t, steps = 0.0, []
    for victim in victims:
        for bait in baits:
            duration = rng.uniform(0.2, 2)
            steps += [Step(t, "block", bait), Step(t + duration, "restore", bait)]
            t += duration + rng.uniform(0.1, 1)
        steps.append(Step(t, "block", victim))
        t += rng.uniform(1, 8)
    return steps


FAMILIES = {
    "Flash attack": (ATTACK, _flash_attack),
    "Slow attack": (ATTACK, _slow_attack),
    "Irregular attack": (ATTACK, _irregular_attack),
    "Sequential backup": (LEGITIMATE, _sequential_backup),
    "Parallel backup": (LEGITIMATE, _parallel_backup),
    "Office work": (LEGITIMATE, _office_work),
}


# Left out of training, to see how the defenses cope with the unknown.
UNSEEN_FAMILIES = {"Disguised attack": (ATTACK, _disguised_attack)}


def generate(count: int, seed: int, families: dict = FAMILIES) -> list[Trial]:
    """Same count and same seed: same scenarios."""
    rng = random.Random(seed)
    names = list(families)
    return [_draw(rng, names[i % len(names)], families[names[i % len(names)]], i) for i in range(count)]


def evaluate(count: int = 300, seed: int = 2026) -> dict:
    if not MIN_COUNT <= count <= MAX_COUNT:
        raise ValueError(f"The number of scenarios must be between {MIN_COUNT} and {MAX_COUNT}.")
    if not 0 <= seed < TRAINING_SEED:
        raise ValueError(f"The seed must be between 0 and {TRAINING_SEED - 1}.")
    trials = generate(count, seed)
    unseen_trials = generate(max(1, count // len(FAMILIES)), seed, UNSEEN_FAMILIES)
    settings = {SIMPLE: DEFAULT_THRESHOLD, ADVANCED: DEFAULT_THRESHOLD, LEARNED: load_model().threshold}
    thresholds = {SIMPLE: THRESHOLDS, ADVANCED: THRESHOLDS, LEARNED: RISK_THRESHOLDS}

    families = []
    for name, (kind, _) in (FAMILIES | UNSEEN_FAMILIES).items():
        matching = [e for e in trials + unseen_trials if e.family == name]
        families.append({"family": name, "kind": kind, "unseen": name in UNSEEN_FAMILIES} | {
            defense: _rate([_measure(e.scenario, defense, threshold)[0] for e in matching])
            for defense, threshold in settings.items()
        })
    return {
        "count": count, "seed": seed, "settings": settings, "families": families,
        "model": [{"variable": VARIABLES[name], "weight": weight} for name, weight in load_model().weights.items()],
        "curves": {d: [summarize(trials, d, threshold) for threshold in thresholds[d]] for d in thresholds},
    }


def summarize(trials: list[Trial], defense: str, threshold: float, model: Model | None = None) -> dict:
    """Results of one defense, set to one threshold, over a set of trials."""
    attacks, benign = [], []
    for trial in trials:
        group = attacks if trial.scenario.kind == ATTACK else benign
        group.append(_measure(trial.scenario, defense, threshold, model))
    return {
        "threshold": threshold,
        "detection": _rate([isolated for isolated, _ in attacks]),
        "false_alarms": _rate([isolated for isolated, _ in benign]),
        "files_lost": mean(lost for _, lost in attacks),
    }


def _draw(rng: random.Random, family: str, definition: tuple, index: int) -> Trial:
    kind, build = definition
    ids = [f"F{i:02d}" for i in range(1, rng.randint(6, 20) + 1)]
    decoy = rng.choice(ids) if rng.random() < 0.5 else None
    # A well-deployed decoy is excluded from backups, and nobody opens it to work.
    targets = [i for i in ids if kind == ATTACK or i != decoy]
    rng.shuffle(targets)
    steps = build(rng, targets)
    return Trial(family, Scenario(
        id=f"trial-{index}", title=family, description="", profile={}, kind=kind,
        files=[FictionalFile(i, i, decoy=i == decoy) for i in ids],
        steps=sorted(steps, key=lambda e: e.t),
    ))


def _block_without_release(rng, files, pause) -> list[Step]:
    t, steps = 0.0, []
    for file in files:
        steps.append(Step(t, "block", file))
        t += pause()
    return steps


def _measure(scenario: Scenario, defense: str, threshold: float, model: Model | None = None) -> tuple[bool, float]:
    """Returns (was the machine isolated?, share of distinct files blocked)."""
    if defense == LEARNED:
        tuned = replace(scenario, risk_threshold=threshold)
        replay = simulate(tuned, defense=defense, detector=LearnedDetector(tuned, model))
    else:
        replay = simulate(replace(scenario, burst_threshold=threshold, accumulation_threshold=threshold), defense=defense)
    isolated = any(e["action"] == "isolate" for e in replay.events)
    affected = {e["target"] for e in replay.events if e["action"] == "block" and e["result"] == SUCCESS}
    return isolated, len(affected) / len(scenario.files)


def _rate(results: list[bool]) -> dict:
    """Observed rate and 95% Wilson confidence interval."""
    n, p, z = len(results), mean(results), 1.96
    center = (p + z * z / (2 * n)) / (1 + z * z / n)
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return {"rate": p, "low": max(0.0, center - margin), "high": min(1.0, center + margin), "n": n}
