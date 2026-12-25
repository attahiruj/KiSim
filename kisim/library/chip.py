"""What parts with a behaviour of their own share, such as digital sensors.

A Chip's module lists its pins and gives a Model (see kisim.logic.model), which says what it does.
Chip puts it into the circuit: it draws its supply current, and each signal pin can drive, pull
or let go, at any moment of a run over time. Signal pins may be left unconnected.
"""

from __future__ import annotations

from kisim.circuit.errors import ModelError
from kisim.library.kind import Kind
from kisim.logic.model import HIGH, LOW, Model, Pin

MOST_PINS = 128  # on one chip
FEED_OHMS = 0.1  # of a board's own supplies
TIE_OHMS = 1e-3  # between pins that are one inside the chip, such as two GND pins
LEAK_OHMS = 100e6  # of a pin that is let go


def source_name(part: int, pin: int, down: bool) -> int:
    """The number of the ngspice source that sets how a pin pulls: up, or down."""
    return (part * MOST_PINS + pin) * 2 + down


class Chip(Kind):
    """Its params() must include those of wired()."""

    timed = True
    supply_pin: tuple[str, ...] = ("VDD", "VCC", "V_{DD}", "+Vs", "+V_{S}", "V+")
    ground_pin: tuple[str, ...] = ("GND", "VSS")
    # The names each signal pin may have on a symbol. The model knows it by the first
    signals: tuple[tuple[str, ...], ...] = ()
    drive_ohms = 25.0  # of a pin held high or low
    thresholds = (LOW, HIGH)  # of the supply: what a pin reads as low, and as high

    def model(self, params: dict) -> Model:
        """A new Model of this part. Called each time the chip gets power."""
        raise NotImplementedError(self.role)

    def least_supply(self, params: dict) -> float:
        """The supply volts it needs to work."""
        return 2.0

    def supply_amps(self, params: dict) -> float:
        """What it draws for itself."""
        return 1e-3

    def own_supply(self, params: dict) -> float | None:
        """Volts, for a board with a supply of its own, such as from USB. Its supply pin, which
        need not be connected, then gives that to the circuit."""
        return None

    # --- What Chip does with those

    @property
    def pins(self) -> tuple[tuple[str, ...], ...]:
        return (self.supply_pin, self.ground_pin, *self.signals)

    def needs_supply(self, part) -> bool:
        """Whether its supply pin must be connected."""
        return True

    def signals_of(self, part) -> tuple[tuple[str, ...], ...]:
        """The signal pins of this part, where they differ within the kind."""
        return self.signals

    def feeds_of(self, part) -> tuple[tuple[tuple[str, ...], float], ...]:
        """Pins that give the circuit a fixed voltage, on a board: their names, and the volts."""
        return ()

    def nets(self, part):
        return tuple(net for _, net in self._wired(part))

    def wired(self, part) -> dict:
        """Params saying which pin each of nets() is: "supply", "ground", a signal's name, or a
        feed's. "signals" are the names of all signal pins, connected or not, and "feeds" the
        volts of each feed."""
        return {
            "wired": tuple(name for name, _ in self._wired(part)),
            "signals": tuple(names[0] for names in self.signals_of(part)),
            "feeds": {names[0]: volts for names, volts in self.feeds_of(part)},
            "digital": frozenset(),
        }

    def _wired(self, part) -> list[tuple[str, str]]:
        found = []
        needed = ("supply", "ground") if self.needs_supply(part) else ("ground",)
        for name, names in (
            ("supply", self.supply_pin), ("ground", self.ground_pin),
            *((names[0], names) for names in self.signals_of(part)),
            *((names[0], names) for names, _ in self.feeds_of(part)),
        ):  # fmt: skip
            pins = [p for p in part.pins if p.name in names] or [
                p for p in part.pins if p.number in names
            ]
            if not pins:
                raise ModelError(f"has no pin called {' or '.join(names)}")
            nets = [pin.net for pin in pins if pin.wired]
            if not nets and name in needed:
                raise ModelError(f"pin {pins[0].name or pins[0].number} is not connected")
            found += [(name, net) for net in dict.fromkeys(nets)]
        return found

    def model_pins(self, params: dict) -> dict[str, Pin]:
        return {
            name: Pin(name, name in params["wired"], self.drive_ohms, self.thresholds)
            for name in params["signals"]
        }

    def sensed_now(self, state, params: dict) -> dict[str, float]:
        """What the chip senses now, by name, if it is a Sensor too."""
        return self.values(state, params) if state is not None and hasattr(self, "values") else {}

    def spice(self, name, nodes, params):
        """Each signal pin is two conductances, up to the supply and down to ground, which follow
        ngspice sources numbered by source_name(). kisim.engine.cosim sets those as it runs."""
        wired, lines, first = params["wired"], [], {}
        for pin, node in zip(wired, nodes):
            if pin in first:
                lines.append(f"rt{name}_{len(lines)} {first[pin]} {node} {TIE_OHMS:g}")
            else:
                first[pin] = node
        ground = first.pop("ground")
        own = self.own_supply(params)
        if own is None:
            supply = first.pop("supply")
            lines.append(f"rs{name} {supply} {ground} {5 / self.supply_amps(params):.6g}")
        else:
            supply = f"own{name}"
            lines.append(f"vo{name} {supply} {ground} {own:g}")
            if "supply" in first:
                lines.append(f"ro{name} {supply} {first.pop('supply')} {FEED_OHMS:g}")
        for feed, volts in params["feeds"].items():
            if feed in first:
                lines += [
                    f"vf{name}_{feed} own{name}_{feed} {ground} {volts:g}",
                    f"rf{name}_{feed} own{name}_{feed} {first.pop(feed)} {FEED_OHMS:g}",
                ]
        for j, (pin, node) in enumerate(first.items()):
            lines.append(f"rl{name}_{j} {node} {ground} {LEAK_OHMS:g}")
            if pin in params["digital"]:
                continue  # kisim.engine.cosim sets that whole net's voltage itself
            index = wired.index(pin)
            up, down = (source_name(int(name), index, side) for side in (False, True))
            lines += [
                f"vx{up} x{up} 0 dc 0 external",
                f"vx{down} x{down} 0 dc 0 external",
                f"bu{name}_{j} {supply} {node} i = v({supply},{node}) * v(x{up})",
                f"bd{name}_{j} {node} {ground} i = v({node},{ground}) * v(x{down})",
            ]
        return lines

    def apply_input(self, name, state, params):
        return []  # its model gets it instead, through kisim.engine.cosim

    def results(self, currents, voltages, params):
        """i is the supply current, and v the supply voltage. On a board with its own supply, i
        is what it gives to the circuit from it."""
        wired = params["wired"]
        own = self.own_supply(params)
        if own is not None:
            given = -sum(i for pin, i in zip(wired, currents) if pin == "supply")
            return {"i": given, "v": own}
        amps = sum(i for pin, i in zip(wired, currents) if pin == "supply")
        return {"i": amps, "v": voltages[wired.index("supply")] - voltages[wired.index("ground")]}
