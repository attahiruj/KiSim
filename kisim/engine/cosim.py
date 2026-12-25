"""Runs chips' models beside an ngspice transient, on one clock.

After each time step ngspice accepts, the models see the circuit's voltages, then run ahead of it
to the first change one of them makes to a pin in the circuit, or to the end of ngspice's next
step. That step is cut short to end just where the change happens. So chips act on the circuit
and on each other at exact times, while they see the circuit's own voltages change up to one
step late.

Nets that only chips use (see kisim.logic.system) stay out of ngspice, except as a source that
follows their voltage, so probes and pull-up resistors read as they should. A net a scope watches
is always ngspice's, so that the scope sees every edge.
"""

from __future__ import annotations

import collections
import ctypes
from collections.abc import Iterable
from dataclasses import replace
from typing import Any

from kisim.circuit.model import Circuit, Component
from kisim.library.chip import MOST_PINS, Chip, source_name
from kisim.logic.model import Pin
from kisim.logic.system import SAME_VOLTS, DigitalNet, System

EDGE = 1e-6  # seconds; the longest step just after a pin changes, so that edges look like edges
# Seconds; the step just after a pin changes on a net where other chips listen. They see the change
# at the end of it: within half a clock of the fastest bus
SOON = 5e-9


def has_chips(circuit: Circuit) -> bool:
    return any(isinstance(component.kind, Chip) for component in circuit.components)


class Cosim:
    def __init__(self, circuit: Circuit, watched: Iterable[str], states: dict[str, Any]):
        """`watched` are the nets scopes record, and `states` each part's input, by UUID."""
        digital = _digital_nets(circuit, set(watched))
        self.components = [
            replace(c, params={**c.params, "digital": _on(c, digital)})
            if isinstance(c.kind, Chip)
            else c
            for c in circuit.components
        ]
        first = len(self.components) * MOST_PINS * 2
        self._followers = {name: first + i for i, name in enumerate(digital)}
        self.table = (ctypes.c_double * (first + len(digital)))()  # each ngspice source's volts

        self._volts: dict[str, float] = {circuit.ground: 0.0}
        self._system = System()
        self._system.output = self._output
        self._numbers: dict[int, tuple[int, int]] = {}  # each pin's two sources, by its id()
        # Changes to pins that ngspice has yet to reach: when, which source, and its value
        self._pending: collections.deque[tuple[float, int, float]] = collections.deque()
        self._chips = {}
        self._own: dict[int, float | None] = {}  # supply volts that are the chip's own, by id()
        self._wiring = []  # each chip, its supply and ground nets, and pins on ngspice's nets
        groups = _groups(self.components, circuit.ground)
        clocks = {group: self._system.add_group() for group in dict.fromkeys(groups.values())}
        self._clock_of = {key: clocks[group] for key, group in groups.items()}  # net, or UUID
        self._nets = {name: DigitalNet(name, scheduler=self._clock_of[name]) for name in digital}
        self._rails: dict[str, float] = {}  # what each pull-up's supply was when last used
        self._heard: set[int] = set()  # sources of pins on ngspice's nets with more than one chip
        self._plain: set[int] = set()  # those with only chips and pull-ups there
        self._after = 0.0  # how far to go after a SOON step, if ngspice's own wish is too careful
        for i, component in enumerate(self.components):
            if isinstance(component.kind, Chip):
                self._add_chip(i, component, states.get(component.uuid))
        for name, net in self._nets.items():
            for component in circuit.components:
                self._add_pull(net, name, component)
            self._system.add_net(net)
        rails = [net for _, *supply, _ in self._wiring for net in supply if net is not None]
        pins = [net for *_, pins in self._wiring for _, net in pins]
        on = collections.Counter(pins)
        plain = set(_digital_nets(circuit, set()))
        for *_, pins in self._wiring:
            for pin, net in pins:
                if on[net] > 1:
                    self._heard.update(self._numbers[id(pin)])
                    if net in plain:
                        self._plain.update(self._numbers[id(pin)])
        self.needs = [n for n in dict.fromkeys([*rails, *on]) if n != circuit.ground]

    def netlist(self, nodes: dict[str, str]) -> list[str]:
        """What to add to the circuit's netlist: the sources that follow digital nets."""
        return [f"vx{n} {nodes[name]} 0 dc 0 external" for name, n in self._followers.items()]

    def set_input(self, uuid: str, state: Any) -> None:
        """What a sensor senses changed. ngspice must be halted."""
        chip, component = self._chips[uuid]
        chip.set_quantities(component.kind.sensed_now(state, component.params))

    def advance(self, time: float, step: float, volts: dict[str, float]) -> float:
        """ngspice has reached `time`, with the nets in `needs` at `volts`, and wants to go on by
        `step` seconds. Returns how far it may."""
        for scheduler in self._system.schedulers:
            scheduler.now = max(scheduler.now, time)
        self._volts.update(volts)
        for chip, supply, ground, pins in self._wiring:
            low = self._volts[ground]
            own = self._own[id(chip)]
            chip.power(own if own is not None else self._volts[supply] - low, low)
            for pin, net in pins:
                chip.sense(pin, self._volts[net])
        self._follow_rails()

        near = 1e-12 + time * 1e-14  # closer than ngspice's clock can tell
        # After a SOON step ngspice wants only twice that. Where no capacitor could ring, skip ahead
        step, self._after = max(step, self._after), 0.0
        changed = heard = False
        plain = True
        while True:
            while self._pending and self._pending[0][0] <= time + near:
                _, source, value = self._pending.popleft()
                self.table[source] = value
                changed = True
                if source in self._heard:
                    heard, plain = True, plain and source in self._plain
            if changed:
                step = min(step, EDGE)  # before running on, as chips soon read what they changed
            if heard and step > 2 * SOON:
                step, self._after = SOON, step - SOON if plain else 0.0
            # With a change waiting, only finish the instant it happens at
            limit = self._pending[0][0] if self._pending else time + step
            if self._run_chips(limit):
                continue
            if not self._pending or self._pending[0][0] > time + near:
                break
        for name, source in self._followers.items():
            self.table[source] = self._nets[name].volts
        if self._pending:
            step = min(step, self._pending[0][0] - time)
        return step

    # --- Inside

    def _run_chips(self, limit: float) -> bool:
        """Run the chips up to `limit`, but only to the first event after which ngspice has a change
        to a pin waiting. Whether there was one."""
        for scheduler in self._system.schedulers:
            while scheduler.run_next(limit):
                if self._pending:
                    return True
        return False

    def _add_chip(self, i: int, component: Component, state: Any) -> None:
        kind, params = component.kind, component.params
        pins = kind.model_pins(params)
        chip = self._system.add_chip(
            component.reference, lambda: kind.model(params), pins, kind.least_supply(params),
            self._clock_of[component.uuid],
        )  # fmt: skip
        chip.quantities = kind.sensed_now(state, params)
        self._chips[component.uuid] = (chip, component)
        nets = {}
        for index, (name, net) in enumerate(zip(params["wired"], component.nets)):
            if name in nets:
                continue  # tied to the first one
            nets[name] = net
            if name in pins and net in self._nets:
                self._nets[net].pins.append((chip, pins[name]))
            elif name in pins:
                self._numbers[id(pins[name])] = (
                    source_name(i, index, False), source_name(i, index, True),
                )  # fmt: skip
        ours = [(pins[n], net) for n, net in nets.items() if n in pins and net not in self._nets]
        self._own[id(chip)] = kind.own_supply(params)
        self._wiring.append((chip, nets.get("supply"), nets["ground"], ours))

    def _add_pull(self, net: DigitalNet, name: str, component: Component) -> None:
        ohms = component.kind.fixed_ohms(component.params)
        if ohms is None or name not in component.nets:
            return
        other = next((n for n in component.nets if n != name), None)
        if other is not None:
            net.pulls.append((1 / ohms, lambda: self._volts.get(other, 0.0)))
            self._rails.setdefault(other, 0.0)

    def _follow_rails(self) -> None:
        moved = [
            rail
            for rail, before in self._rails.items()
            if abs(self._volts.get(rail, 0.0) - before) > SAME_VOLTS
        ]
        if moved:
            for rail in moved:
                self._rails[rail] = self._volts[rail]
            for net in self._nets.values():
                self._system.refresh(net)

    def _output(self, chip, pin: Pin) -> None:
        up, down = self._numbers.get(id(pin), (None, None))
        if up is not None:  # None for a pin that is not connected
            now = chip.scheduler.now
            # In order of time, as another group of chips may have got further already
            place = len(self._pending)
            while place and self._pending[place - 1][0] > now:
                place -= 1
            self._pending.insert(place, (now, up, pin.up))
            self._pending.insert(place + 1, (now, down, pin.down))


def _groups(components: list[Component], ground: str) -> dict[str, str]:
    """Which parts may affect each other's signals: a name of its group for each part's UUID and
    each of its nets. Supplies and ground connect none, but any part between two nets does."""
    rails = {ground} | {
        net
        for c in components
        if isinstance(c.kind, Chip)
        for name, net in zip(c.params["wired"], c.nets)
        if name not in c.params["signals"]
    }
    above: dict[str, str] = {}

    def top(key: str) -> str:
        while above.setdefault(key, key) != key:
            key = above[key]
        return key

    for c in components:
        for net in c.nets:
            if net not in rails:
                above[top(net)] = top(c.uuid)
        top(c.uuid)
    return {key: top(key) for key in list(above)}


def _on(component: Component, nets: list[str]) -> frozenset[str]:
    """The names of a chip's pins that are on these nets."""
    pairs = zip(component.params["wired"], component.nets)
    return frozenset(name for name, net in pairs if net in nets)


def _digital_nets(circuit: Circuit, watched: set[str]) -> list[str]:
    """The nets with nothing on them but chips' signal pins, and resistors to those chips' own
    supplies, to what a board supplies, or to ground."""
    parts = collections.defaultdict(list)
    for component in circuit.components:
        if component.kind.in_circuit:
            for net in dict.fromkeys(component.nets):
                parts[net].append(component)
    rails = {
        net
        for component in circuit.components
        if isinstance(component.kind, Chip)
        for name, net in zip(component.params["wired"], component.nets)
        if name not in component.params["signals"]
    }
    found = []
    for net, components in parts.items():
        if net == circuit.ground or net in watched or net in rails:
            continue
        chips = [c for c in components if isinstance(c.kind, Chip)]
        # A pin on two nets ties them together, which only ngspice works out
        tied = any(
            c.params["wired"].count(name) > 1
            for c in chips
            for name, on in zip(c.params["wired"], c.nets)
            if on == net
        )
        others = [c for c in components if c not in chips]
        pulls = all(
            c.kind.fixed_ohms(c.params) is not None
            and all(other in rails or other in (net, circuit.ground) for other in c.nets)
            for c in others
        )
        if chips and pulls and not tied:
            found.append(net)
    return found
