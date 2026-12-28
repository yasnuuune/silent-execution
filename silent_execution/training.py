"""Training of the learned defense, by gradient descent.

Three separate sets of scenarios, so the model is never graded on what it has already seen:
training (learn the weights), validation (choose the threshold), test (the benchmark).
"""

import json

from .behavior import MODEL_FILE, VARIABLES, Behavior, Model, sigmoid
from .benchmark import (
    RISK_THRESHOLDS,
    TRAINING_SEED,
    VALIDATION_SEED,
    Trial,
    generate,
    summarize,
)
from .detection import LEARNED, NONE
from .engine import simulate
from .scenario import ATTACK

COUNT = 600
ITERATIONS = 1500
LEARNING_RATE = 2.0
REGULARIZATION = 1e-4
MAX_FALSE_ALARMS = 0.05


def train(count: int = COUNT, iterations: int = ITERATIONS) -> dict:
    examples = _prepare(generate(count, TRAINING_SEED))
    weights, bias = _descend(examples, iterations)
    model = Model(weights, bias, threshold=0.5)

    validation = generate(count, VALIDATION_SEED)
    points = [summarize(validation, LEARNED, threshold, model) for threshold in RISK_THRESHOLDS]
    acceptable = [p for p in points if p["false_alarms"]["rate"] <= MAX_FALSE_ALARMS]
    # Among the thresholds that disturb few people, keep the one that loses the fewest files.
    chosen = min(acceptable or points[-1:], key=lambda p: p["files_lost"])
    return {
        "weights": {name: round(value, 4) for name, value in weights.items()},
        "bias": round(bias, 4),
        "threshold": chosen["threshold"],
        "training_scenarios": count,
        "training_seed": TRAINING_SEED,
        "validation_seed": VALIDATION_SEED,
    }


def save_model(model: dict) -> None:
    MODEL_FILE.write_text(json.dumps(model, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _prepare(trials: list[Trial]) -> list[tuple[list[float], int, float]]:
    """One example per block: (variables, 1 if attack, importance)."""
    examples = []
    for trial in trials:
        tracker = Behavior(len(trial.scenario.files))
        measurements = []
        for event in simulate(trial.scenario, defense=NONE).events:
            tracker.record(event)
            if event["action"] == "block":
                measurements.append(list(tracker.measure(event["t"]).values()))
        attack = int(trial.scenario.kind == ATTACK)
        # Every scenario weighs the same, whether it has 2 blocks or 20.
        examples += [(measurement, attack, 1 / (len(measurements) * len(trials))) for measurement in measurements]
    return examples


def _descend(examples: list[tuple[list[float], int, float]], iterations: int) -> tuple[dict[str, float], float]:
    weights, bias = [0.0] * len(VARIABLES), 0.0
    for _ in range(iterations):
        gradient, bias_gradient = [REGULARIZATION * p for p in weights], 0.0
        for variables, attack, importance in examples:
            z = bias + sum(p * v for p, v in zip(weights, variables))
            error = (sigmoid(z) - attack) * importance
            bias_gradient += error
            for i, value in enumerate(variables):
                gradient[i] += error * value
        weights = [p - LEARNING_RATE * g for p, g in zip(weights, gradient)]
        bias -= LEARNING_RATE * bias_gradient
    return dict(zip(VARIABLES, weights)), bias
