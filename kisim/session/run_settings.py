"""How a simulation runs: its speed against real time, its largest step, and whether Start
waits for the play button. Set in the floater's settings section (see kisim.ui.panel).

Speed and step are kept per schematic, as they suit a circuit. Whether to start paused is a
habit, so it is kept once for every schematic. They live next to the panel's position, in the
user's settings folder, in run.json. A missing or damaged file just means the defaults.
"""

from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass
from pathlib import Path

FASTEST = 0.0  # a speed of 0 stands for as fast as the computer can go
SPEEDS = (0.01, 0.1, 0.25, 0.5, 1.0, 2.0, 5.0, 10.0, FASTEST)  # slowest to fastest
AUTO = 0.0  # a step of 0 lets KiSim pick it from the circuit and its scopes
STEPS = tuple(float(f"{m}e{e}") for e in range(-7, -3) for m in (1, 2, 5)) + (1e-3,)  # 100 ns..1 ms


@dataclass
class RunSettings:
    speed: float = 1.0  # simulated seconds per real second, or FASTEST
    step: float = AUTO  # the largest step in seconds, or AUTO
    start_paused: bool = False

    @property
    def engine_speed(self) -> float:
        """The speed as the engine takes it: FASTEST is infinite."""
        return math.inf if self.speed == FASTEST else self.speed


def speed_text(speed: float) -> str:
    if speed == FASTEST:
        return "Fastest"
    return f"{speed:g}\u00d7"


def step_speed(speed: float, by: int) -> float:
    """The next speed up (by = 1) or down (by = -1), staying at the ends."""
    i = _index(SPEEDS, speed)
    return SPEEDS[min(max(i + by, 0), len(SPEEDS) - 1)]


def step_step(step: float, by: int, current: float) -> float:
    """The next largest step: by = -1 is finer, by = 1 coarser, and coarser than the coarsest
    is AUTO. From AUTO, finer starts from `current`, the step the engine uses now."""
    if step == AUTO:
        if by > 0:
            return AUTO
        finer = [s for s in STEPS if s < current * 0.999]
        return finer[-1] if finer else STEPS[0]
    i = _index(STEPS, step) + by
    if i >= len(STEPS):
        return AUTO
    return STEPS[max(i, 0)]


def _index(values, value: float) -> int:
    """Where `value` is in `values`, or the nearest on a log scale (0 matches 0)."""
    if value in values:
        return values.index(value)
    positive = [(i, v) for i, v in enumerate(values) if v > 0]
    if value <= 0 or not positive:
        return len(values) - 1
    return min(positive, key=lambda iv: abs(math.log(iv[1] / value)))[0]


def settings_file() -> Path:
    from kisim.ui.panel import settings_path

    return settings_path().with_name("run.json")


def load(key: str, path: Path | None = None) -> RunSettings:
    """The settings for `key`, a schematic's path, or the defaults."""
    settings = RunSettings()
    try:
        data = json.loads((path or settings_file()).read_text())
    except (OSError, ValueError):
        return settings
    if not isinstance(data, dict):
        return settings
    settings.start_paused = data.get("start_paused") is True
    saved = data.get("schematics", {})
    saved = saved.get(key) if isinstance(saved, dict) else None
    if isinstance(saved, dict):
        speed, step = saved.get("speed"), saved.get("step")
        if isinstance(speed, (int, float)) and (speed in SPEEDS):
            settings.speed = float(speed)
        if isinstance(step, (int, float)) and (step == AUTO or step in STEPS):
            settings.step = float(step)
    return settings


def save(key: str, settings: RunSettings, path: Path | None = None) -> None:
    path = path or settings_file()
    try:
        data = json.loads(path.read_text())
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        data = {}
    data["start_paused"] = settings.start_paused
    schematics = data.get("schematics")
    if not isinstance(schematics, dict):
        schematics = {}
    schematics[key] = {"speed": settings.speed, "step": settings.step}
    data["schematics"] = schematics
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_text(json.dumps(data, indent=1) + "\n")
        os.replace(temporary, path)
    except OSError:
        pass  # a read-only home just means KiSim forgets
