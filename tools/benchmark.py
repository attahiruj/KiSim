"""How fast circuits with chips run, as simulated seconds per real second. Takes a few seconds.

    .venv/bin/python tools/benchmark.py

Eight pins each drive 100 kohm and 10 pF, all changing together. KiSim's compiled code (see
kisim/engine/native.py) makes a large difference; set KISIM_NATIVE to try it.
"""

import math
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from support.circuits import part

from kisim import library
from kisim.circuit import model
from kisim.engine import native
from kisim.engine.transient import TransientEngine
from kisim.library.chip import Chip
from kisim.logic.model import Model

SECONDS = 2.0  # of real time, each
PINS = [f"P{i}" for i in range(8)]


class TogglerModel(Model):
    def start(self):
        self.high = False
        self.toggle()

    def toggle(self):
        self.high = not self.high
        for name in PINS:
            self.pin(name).drive(self.high)
        self.after(self.params["every"], self.toggle)


class Toggler(Chip):
    role = "toggler"
    signals = tuple((name,) for name in PINS)
    every = 1e-3

    def params(self, part):
        return {**self.wired(part), "every": self.every}

    def model(self, params):
        return TogglerModel(params)


def speed(every: float, digital: bool) -> float:
    kind = Toggler()
    kind.every = every
    library.use([*library.BUILT_IN, kind])
    supply = part(
        "V1",
        "",
        {"Role": "vsource", "V": "5", "Version": "1"},
        ("1", "+", "VCC"),
        ("2", "-", "GND"),
    )
    signals = [(str(i + 3), name, name) for i, name in enumerate(PINS)]
    power = (("1", "VDD", "VCC"), ("2", "GND", "GND"))
    parts = [supply, part("U1", "", {"Role": "toggler"}, *power, *signals)]
    for name in PINS:
        ends = (("1", "", name), ("2", "", "GND"))
        parts.append(part(f"R{name}", "100k", {"Role": "resistor"}, *ends))
        if not digital:
            parts.append(part(f"C{name}", "10p", {"Role": "capacitor"}, *ends))
    engine = TransientEngine(model.build(parts), speed=math.inf, watch=[])
    engine.start()
    began = time.monotonic()
    time.sleep(SECONDS)
    engine.step()
    result = engine.time / (time.monotonic() - began)
    engine.stop()
    return result


if __name__ == "__main__":
    sys.setswitchinterval(0.0005)  # as during a run
    print("compiled code:", "yes" if native.library() else "no")
    for every in (1e-3, 1e-4, 1e-5):
        for digital in (False, True):
            where = "digital nets" if digital else "in ngspice"
            print(f"8 pins every {every * 1e6:4.0f} us, {where:12}: {speed(every, digital):6.2f}x")
