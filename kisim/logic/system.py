"""Chips and the digital nets between them, kept to one simulated clock.

A digital net has only chips' pins on it, and perhaps resistors up to a supply or down to ground.
Its voltage follows from who drives it, so it needs no ngspice, however fast it changes. Any other
net belongs to the circuit: ngspice gives its voltage through sense(), and is told what the pins
there do through `outputs`.

Chips that nothing but their supplies connects need not keep step. Each such group has a Scheduler,
or two processors that have nothing to do with each other would stop for each other's every change.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from kisim.logic.model import Model, Pin
from kisim.logic.scheduler import LogicError, Scheduler

SAME_VOLTS = 1e-3  # a supply that moves less than this changes no digital net


@dataclass
class DigitalNet:
    name: str
    # Resistors on it: siemens, and the volts at their other end when last seen
    pulls: list[tuple[float, Callable[[], float]]] = field(default_factory=list)
    pins: list[tuple[Chip, Pin]] = field(default_factory=list)
    volts: float = 0.0
    scheduler: Scheduler | None = None  # its group's, or else the first one

    def resolve(self) -> float:
        """Its voltage to ground, from everything that pulls on it. 0 when nothing does."""
        siemens = sum(s for s, _ in self.pulls)
        amps = sum(s * volts() for s, volts in self.pulls)
        for chip, pin in self.pins:
            siemens += pin.up + pin.down
            amps += pin.up * (chip.ground + chip.supply) + pin.down * chip.ground
        self.volts = amps / siemens if siemens else 0.0
        return self.volts


class Chip:
    """One part with a Model: its pins, its power, and the model while it has power."""

    def __init__(
        self,
        system: System,
        reference: str,
        make: Callable[[], Model],
        pins: dict[str, Pin],
        least: float,
        scheduler: Scheduler,
    ):
        """`make` gives a new Model, and `least` is the supply volts it needs."""
        self.scheduler = scheduler
        self.reference = reference
        self.pins = pins
        self.quantities: dict[str, float] = {}
        self.supply = 0.0  # volts, over its own ground
        self.ground = 0.0  # volts
        self.model: Model | None = None
        self._system, self._make, self._least = system, make, least
        self._shown = 0.0, 0.0  # the supply and ground its digital nets were last worked out with

    def power(self, supply: float, ground: float = 0.0) -> None:
        """What its supply pins get now. Starts or stops the model."""
        self.supply, self.ground = supply, ground
        if max(abs(supply - self._shown[0]), abs(ground - self._shown[1])) > SAME_VOLTS:
            self._shown = supply, ground
            self._system.supply_changed(self)
        # Just under, despite rounding; and it must fall well below to stop
        enough = self._least * (0.999 if self.model is None else 0.95)
        if self.model is None and supply >= enough:
            self.model = self._make()
            self.model.pins = self.pins
            self.model.quantities = dict(self.quantities)
            self.model.supply = supply
            self.model.attach(self.scheduler, lambda action: self._system.guard(self, action))
            for pin in self.pins.values():
                pin.changed = lambda pin: self._system.pin_changed(self, pin)
            self._system.guard(self, self.model.start)
        elif self.model is not None and supply < enough:
            model, self.model = self.model, None
            model.detach()
            for pin in self.pins.values():
                pin._watchers.clear()
                pin.device = None
                self._system.pin_changed(self, pin)
        elif self.model is not None:
            self.model.supply = supply

    def sense(self, pin: Pin, volts: float) -> None:
        """The voltage to ground of the net a pin is on."""
        self._system.guard(self, lambda: pin.sense(volts - self.ground, self.supply))

    def set_quantities(self, values: dict[str, float]) -> None:
        self.quantities = dict(values)
        if self.model is not None:
            self.model.quantities = dict(values)
            self._system.guard(self, self.model.sensed)


class System:
    def __init__(self):
        self.scheduler = Scheduler()
        self.schedulers = [self.scheduler]  # one for each group
        self.chips: list[Chip] = []
        # Called when a pin on one of the circuit's own nets changes what it does
        self.output: Callable[[Chip, Pin], None] = lambda chip, pin: None
        self._net_of: dict[int, DigitalNet] = {}  # by id() of the pin
        self._stale: set[int] = set()  # id() of digital nets to work out again

    def add_group(self) -> Scheduler:
        """A clock for chips that no net but a supply connects to those of another."""
        self.schedulers.append(Scheduler())
        return self.schedulers[-1]

    def add_chip(self, reference, make, pins: dict[str, Pin], least: float, scheduler=None) -> Chip:
        """`scheduler` is its group's, or else the first one."""
        chip = Chip(self, reference, make, pins, least, scheduler or self.scheduler)
        self.chips.append(chip)
        return chip

    def add_net(self, net: DigitalNet) -> None:
        net.scheduler = net.scheduler or self.scheduler
        for _, pin in net.pins:
            self._net_of[id(pin)] = net
            pin.peers = [other for _, other in net.pins if other is not pin]

    def pin_changed(self, chip: Chip, pin: Pin) -> None:
        net = self._net_of.get(id(pin))
        if net is None:
            self.output(chip, pin)
        else:
            self.refresh(net)

    def supply_changed(self, chip: Chip) -> None:
        for pin in chip.pins.values():
            net = self._net_of.get(id(pin))
            if net is not None and (pin.up or pin.down):
                self.refresh(net)

    def refresh(self, net: DigitalNet) -> None:
        """Work a digital net out again, once whatever is happening now is done."""
        if id(net) in self._stale:
            return
        self._stale.add(id(net))
        net.scheduler.at(net.scheduler.now, lambda: self._settle(net))

    def guard(self, chip: Chip, action: Callable[[], None]) -> None:
        """Run a model's code, naming the part if it fails."""
        try:
            action()
        except LogicError:
            raise
        except Exception as error:
            raise LogicError(
                f"{chip.reference}'s model failed: {type(error).__name__}: {error}"
            ) from error

    def _settle(self, net: DigitalNet) -> None:
        self._stale.discard(id(net))
        volts = net.resolve()
        for chip, pin in net.pins:
            chip.sense(pin, volts)
