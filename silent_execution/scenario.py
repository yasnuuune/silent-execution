"""Reads and validates JSON scenarios."""

import json
import math
from dataclasses import dataclass
from pathlib import Path

from .registry import AVAILABLE, STATES, FictionalFile

CATEGORIES = ("credentials", "cookies", "history")
ACTIONS = ("read_profile", "block", "restore")
ATTACK = "attack"
LEGITIMATE = "legitimate"
ALL = "*"
MAX_FILES = 500
MAX_STEPS = 2000
MAX_EVENTS = 20_000


class ScenarioError(ValueError):
    """Unreadable or inconsistent scenario."""


@dataclass(frozen=True)
class Step:
    t: float
    action: str
    target: str | None = None
    categories: tuple[str, ...] = ()


@dataclass(frozen=True)
class Scenario:
    id: str
    title: str
    description: str
    profile: dict[str, list]
    files: list[FictionalFile]
    steps: list[Step]
    burst_threshold: int = 3
    window_s: float = 10
    accumulation_threshold: int = 3
    hold_s: float = 20
    kind: str = ATTACK
    risk_threshold: float | None = None  # None: threshold saved with the model


def load_scenario(path: str | Path) -> Scenario:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except OSError as error:
        raise ScenarioError(f"Unreadable file: {error.strerror or error}.") from None
    except UnicodeDecodeError:
        raise ScenarioError("The file must be encoded in UTF-8.") from None
    except json.JSONDecodeError as error:
        raise ScenarioError(f"Invalid JSON, line {error.lineno}: {error.msg}.") from None
    return from_dict(data)


def from_dict(data: object) -> Scenario:
    """Validates the content and builds the scenario."""
    _require(isinstance(data, dict), "The scenario must be a JSON object.")
    try:
        json.dumps(data, ensure_ascii=False).encode("utf-8")
    except UnicodeEncodeError:
        raise ScenarioError("The scenario contains invalid Unicode characters.") from None

    profile = data.get("profile", {})
    _require(isinstance(profile, dict), "\"profile\" must be an object.")
    for category, entries in profile.items():
        _require(category in CATEGORIES, f"Unknown profile category: \"{category}\".")
        _require(isinstance(entries, list), f"\"profile.{category}\" must be a list.")

    files = [_read_file(f, i) for i, f in enumerate(_list(data, "files"), 1)]
    _require(0 < len(files) <= MAX_FILES, f"There must be between 1 and {MAX_FILES} fictional files.")
    ids = [f.id for f in files]
    _require(len(ids) == len(set(ids)), "Two fictional files have the same id.")

    steps = [_read_step(e, i) for i, e in enumerate(_list(data, "steps"), 1)]
    _require(0 < len(steps) <= MAX_STEPS, f"There must be between 1 and {MAX_STEPS} steps.")
    volume = sum(len(files) if e.target == ALL else 1 for e in steps)
    _require(volume <= MAX_EVENTS, "The scenario would produce too many events.")

    detection = data.get("detection", {})
    _require(isinstance(detection, dict), "\"detection\" must be an object.")
    settings = {
        "burst_threshold": detection.get("burst_threshold", 3),
        "window_s": detection.get("window_s", 10),
        "accumulation_threshold": detection.get("accumulation_threshold", 3),
        "hold_s": detection.get("hold_s", 20),
    }
    for name, value in settings.items():
        if name.endswith("threshold"):
            _require(type(value) is int and value >= 1, f"\"{name}\" must be a positive integer.")
        else:
            _require(_is_number(value) and value > 0, f"\"{name}\" must be a positive number.")

    kind = data.get("kind", ATTACK)
    _require(kind in (ATTACK, LEGITIMATE), f"\"kind\" must be \"{ATTACK}\" or \"{LEGITIMATE}\".")

    identifier = _text(data, "id", "The scenario")
    return Scenario(
        id=identifier,
        title=str(data.get("title") or identifier),
        description=str(data.get("description") or ""),
        profile=profile,
        files=files,
        # The sort is stable: two steps at the same time keep the order they were written in.
        steps=sorted(steps, key=lambda e: e.t),
        kind=kind,
        **settings,
    )


def _read_file(raw: object, index: int) -> FictionalFile:
    where = f"File no. {index}"
    _require(isinstance(raw, dict), f"{where} must be an object.")
    identifier = _text(raw, "id", where)
    _require(identifier != ALL, f"{where} cannot be called \"{ALL}\".")
    state = raw.get("state", AVAILABLE)
    _require(state in STATES, f"{where}: the state must be \"available\" or \"blocked\".")
    decoy = raw.get("decoy", False)
    _require(isinstance(decoy, bool), f"{where}: \"decoy\" must be true or false.")
    return FictionalFile(identifier, str(raw.get("name") or identifier), state, decoy)


def _read_step(raw: object, index: int) -> Step:
    where = f"Step no. {index}"
    _require(isinstance(raw, dict), f"{where} must be an object.")
    t = raw.get("t")
    _require(_is_number(t) and 0 <= t <= 86_400, f"{where}: \"t\" must be between 0 and 86400 s.")
    # JavaScript rewrites 4.0 as 4: without a single form, the fingerprint of an export would change.
    t = int(t) if t == int(t) else t
    action = raw.get("action")
    _require(action in ACTIONS, f"{where}: unknown action. Possible actions: {', '.join(ACTIONS)}.")
    if action != "read_profile":
        return Step(t, action, target=_text(raw, "target", where))
    categories = raw.get("categories", list(CATEGORIES))
    _require(
        isinstance(categories, list) and categories and all(c in CATEGORIES for c in categories),
        f"{where}: possible categories: {', '.join(CATEGORIES)}.",
    )
    return Step(t, action, categories=tuple(categories))


def _list(data: dict, key: str) -> list:
    value = data.get(key)
    _require(isinstance(value, list), f"\"{key}\" must be a list.")
    return value


def _text(data: dict, key: str, where: str) -> str:
    value = data.get(key)
    _require(isinstance(value, str) and value.strip(), f"{where}: \"{key}\" is required.")
    return value.strip()


def _is_number(value: object) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _require(condition: object, message: str) -> None:
    if not condition:
        raise ScenarioError(message)
