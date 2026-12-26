"""Run the circuit over time, in real time, with ngspice's shared library in the background.

Used instead of Engine when a circuit has timed parts (see Kind.timed), such as a scope or a sine
source. ngspice runs a transient analysis in its own thread and hands over every time step. This
module records the nets that scopes watch into a Capture, slows ngspice down to real time, and
answers the same questions Engine does, from the latest step. Clicks pause ngspice for a moment
to change the part, then let it carry on, so the waveforms continue rather than restart.

Knows nothing about KiCad's API.
"""

from __future__ import annotations

import collections
import threading
import time
from typing import Any

from kisim.circuit.model import Circuit
from kisim.engine.cosim import Cosim, has_chips
from kisim.engine.ngspice import (
    EngineError,
    VecValuesAll,
    _ngspice,
    initial_inputs,
    netlist,
    nodes,
)
from kisim.library.chip import Chip
from kisim.logic.scheduler import LogicError
from kisim.scope.capture import Capture

DEFAULT_STEP = 1e-4  # seconds; the largest step ngspice takes when nothing sets a smaller one
SMALLEST_STEP = 1e-9
STEPS_PER_PERIOD = 50  # at least, for the fastest part's period
STOP_TIME = 1e7  # simulated seconds; a run never gets there
# ngspice's own is 0.5, with which the current of an LED just switched off flips between + and - at
# each step for up to a second, so it seems to glow. A little less ends that within milliseconds, and
# costs a lossless LC circuit 0.4 % of its swing in ten cycles.
DAMPING = 0.499
SNAPSHOT_WAIT = 0.2  # seconds step() waits for ngspice's next time step
LONGEST_SLEEP = 0.02  # seconds ngspice's thread sleeps at once while ahead of real time
LONGEST_LAG = 0.25  # seconds the simulation may fall behind real time before it stops catching up
LIGHT_WINDOW = 0.05  # simulated seconds, at full speed, that a light's brightness is the mean of
RATE_WINDOW = 1.0  # seconds over which the speed against real time is measured


def step_for(circuit: Circuit, finest: float | None = None) -> float:
    """The largest step for `circuit`: small enough for its fastest part's period and for
    `finest`, such as a scope's time base, if given."""
    step = DEFAULT_STEP
    for component in circuit.components:
        period = component.kind.period(component.params)
        if period:
            step = min(step, period / STEPS_PER_PERIOD)
    if finest:
        step = min(step, finest)
    return max(step, SMALLEST_STEP)


class TransientEngine:
    def __init__(
        self,
        circuit: Circuit,
        max_step: float | None = None,
        speed: float = 1.0,
        watch: list[str] | None = None,
    ):
        """`speed` is simulated seconds per real second. `watch` lists the nets to record;
        by default, those of the parts that capture, such as scopes with inputs wired."""
        self._circuit = circuit
        self._components = circuit.components
        self._index = {component.uuid: i for i, component in enumerate(circuit.components)}
        self._nodes = nodes(circuit)
        self._spice = _ngspice()
        if watch is None:
            watch = []
            for component in circuit.components:
                if component.kind.captures:
                    watch += [net for net in component.nets if net not in watch]
        self.capture = Capture(list(watch))
        self.speed = speed
        self.max_step = max_step or step_for(circuit)

        self._states: dict[str, Any] = initial_inputs(circuit.components)
        self._cosim: Cosim | None = None  # runs the chips, in a circuit that has any
        self._results: dict[str, dict[str, float]] = {}
        self._voltages: dict[str, float] = {}

        # Shared with ngspice's thread
        self._want = threading.Event()  # step() wants the next time step's values
        self._got = threading.Event()
        self._snapshot: dict[str, float] = {}
        self._columns: _Columns | None = None
        # Each light's amps, added up over the time since step() last looked, and their mean then
        self._light_sums: list[float] = []
        self._light_from = 0.0
        self._light_means: dict[int, float] = {}
        self._chip_volts: dict[str, float] = {}  # of the nets the chips need, at the latest step
        self._failure: str | None = None
        self.time = 0.0  # simulated seconds at the latest step

        self._started = False
        self._paused = False
        self._origin = 0.0  # time.monotonic() at simulated time 0, moved on by pauses
        self._paused_at = 0.0
        self._rates: collections.deque[tuple[float, float]] = collections.deque()
        self._load()

    # --- Running

    def start(self) -> None:
        """Start simulating, from the circuit's DC operating point at time 0."""
        self._spice.on_data = self._receive
        self._spice.on_step = self._advance if self._cosim is not None else None
        self._origin = time.monotonic()
        self._started, self._paused = True, False
        self._spice.run_in_background()

    def pause(self) -> None:
        if self._started and not self._paused:
            self._spice.halt()
            self._paused, self._paused_at = True, time.monotonic()

    def resume(self) -> None:
        if self._started and self._paused:
            self._origin += time.monotonic() - self._paused_at
            self._paused = False
            self._rates.clear()
            self._spice.resume()

    @property
    def paused(self) -> bool:
        return self._paused

    def set_speed(self, speed: float) -> None:
        """Run at `speed` simulated seconds per real second from now on, without restarting;
        math.inf for as fast as it can."""
        if speed <= 0:
            raise ValueError(speed)
        # Pacing measures from the origin, so move it to where the new speed puts it now
        self._origin = time.monotonic() - (self.time / speed if speed != float("inf") else 0.0)
        if self._paused:
            self._paused_at = time.monotonic()
        self.speed = speed
        self._rates.clear()

    def stop(self) -> None:
        if self._started:
            self._spice.halt()
            self._spice.on_data = self._spice.on_step = None
            self._started = False

    def restart(self, max_step: float | None = None) -> None:
        """Start again from time 0, with a new largest step if given. Inputs are kept."""
        paused = self._paused
        self.stop()
        if max_step:
            self.max_step = max(max_step, SMALLEST_STEP)
        self.capture.clear()
        self._load()
        self.start()
        if paused:
            self.pause()

    def reset(self) -> None:
        """Start again from time 0 with every part that takes clicks as it starts, such as
        switches open and fuses whole: as if just started. A pause is kept."""
        self._states = initial_inputs(self._components)
        self.restart()

    def ensure_step(self, max_step: float) -> bool:
        """Restart with a smaller step if the current one is well above `max_step`, such as
        when a scope's time base is made faster. Returns whether it restarted."""
        if max_step < self.max_step / 1.5:
            self.restart(max_step)
            return True
        return False

    def rate(self) -> float | None:
        """Simulated seconds per real second lately, or None until known."""
        if len(self._rates) < 2:
            return None
        (wall0, sim0), (wall1, sim1) = self._rates[0], self._rates[-1]
        return (sim1 - sim0) / (wall1 - wall0) if wall1 > wall0 else None

    # --- What Engine offers too

    def set_input(self, uuid: str, state: Any) -> None:
        """Set a part's input, such as a button's pressed state. Takes effect at once."""
        i = self._index[uuid]
        self._states[uuid] = state
        component = self._components[i]
        commands = component.kind.apply_input(str(i), state, component.params)
        running = self._started and not self._paused
        if running:
            self._spice.halt()
        for command in commands:
            self._spice.command(command)
        if isinstance(component.kind, Chip):
            self._cosim.set_input(uuid, state)
        if running:
            self._spice.resume()

    def step(self) -> None:
        """Take the values of ngspice's next time step, and let parts that change by
        themselves, such as fuses, react to them. Raises EngineError if ngspice has stopped."""
        if self._failure:
            raise EngineError(self._failure)
        if self._started and not self._paused:
            if not self._spice.running():
                messages = [m for m in self._spice.messages() if "stdout" not in m][-6:]
                self._failure = "ngspice stopped simulating:\n" + "\n".join(messages)
                raise EngineError(self._failure)
            self._got.clear()
            self._want.set()
            self._got.wait(SNAPSHOT_WAIT)
        snapshot = self._snapshot
        self._voltages = {net: self._value(snapshot, node) for net, node in self._nodes.items()}
        self._results = {}
        for i, component in enumerate(self._components):
            voltages = tuple(self._voltages[net] for net in component.nets)
            if component.kind.in_circuit:
                currents = tuple(
                    snapshot.get(f"vsense{i}_{j}#branch", 0.0) for j in range(len(component.nets))
                )
            else:
                currents = (0.0,) * len(component.nets)
            found = component.kind.results(currents, voltages, component.params)
            if i in self._light_means:
                mean = (self._light_means[i], *currents[1:])
                seen = component.kind.results(mean, voltages, component.params)
                found = {**found, "glow": seen["glow"]}
            self._results[component.uuid] = found
        for uuid, state in list(self._states.items()):
            component = self._components[self._index[uuid]]
            settled = component.kind.settle(state, self._results[uuid], component.params)
            if settled != state:
                self.set_input(uuid, settled)

        now = time.monotonic()
        self._rates.append((now, self.time))
        while self._rates and now - self._rates[0][0] > RATE_WINDOW:
            self._rates.popleft()

    def read(self) -> dict[str, dict[str, float]]:
        """What each part reports at the latest step, by UUID."""
        return self._results

    def voltages(self) -> dict[str, float]:
        """The voltage of each simulated net to ground at the latest step, by net name."""
        return self._voltages

    def inputs(self) -> dict[str, Any]:
        return dict(self._states)

    # --- Inside

    def _load(self) -> None:
        step = f"{self.max_step:.6g}"
        if has_chips(self._circuit):
            self._cosim = Cosim(self._circuit, self.capture.nets, self._states)
            self._components = self._cosim.components
            self._spice.follow(self._cosim.table)
        lines = netlist(self._components, self._nodes)
        if self._cosim is not None:
            lines += self._cosim.netlist(self._nodes)
        # Keep nothing in ngspice's memory: every step comes through _receive instead
        lines += [
            f".options xmu={DAMPING}",
            ".save none",
            f".tran {step} {STOP_TIME:g} 0 {step}",
            ".end",
        ]
        self._spice.load(lines)
        for uuid, state in self._states.items():
            i = self._index[uuid]
            component = self._components[i]
            for command in component.kind.apply_input(str(i), state, component.params):
                self._spice.command(command)
        self._columns = None
        self._light_from, self._light_means = 0.0, {}
        self._light_looks: collections.deque[tuple[float, list[float]]] = collections.deque()
        self._snapshot = {}
        self._failure = None
        self.time = 0.0
        self._rates.clear()

    @staticmethod
    def _value(snapshot: dict[str, float], node: str) -> float:
        return 0.0 if node == "0" else snapshot.get(node, 0.0)

    def _receive(self, data: VecValuesAll) -> None:
        """One time step, in ngspice's thread. Must not raise."""
        try:
            vectors = data.vecsa
            if self._columns is None:
                needs = self._cosim.needs if self._cosim is not None else []
                self._columns = _Columns(
                    data,
                    [self._nodes[n] for n in self.capture.nets],
                    {net: self._nodes[net] for net in needs},
                    [i for i, c in enumerate(self._components) if c.kind.glows],
                )
                self._light_sums = [0.0] * len(self._columns.lights)
                self._light_last = [0.0] * len(self._columns.lights)
            columns = self._columns
            now = vectors[columns.time].contents.creal
            if columns.lights:
                since = now - self.time
                for k, (_, c) in enumerate(columns.lights):
                    current = vectors[c].contents.creal
                    # The mean of the step's two ends, as a current that should be 0 may flip
                    # between + and - at each step: see DAMPING
                    self._light_sums[k] += abs(current + self._light_last[k]) / 2 * since
                    self._light_last[k] = current
            self.time = now
            if columns.watched:
                self.capture.append(
                    now,
                    [vectors[c].contents.creal if c >= 0 else 0.0 for c in columns.watched],
                )
            if columns.chips:
                self._chip_volts = {
                    net: vectors[c].contents.creal for net, c in columns.chips.items()
                }
            if self._want.is_set():
                self._snapshot = {
                    name: vectors[c].contents.creal for name, c in columns.every.items()
                }
                if columns.lights and now > self._light_from:
                    # A busy computer simulates little between two looks: a pulse or two of PWM,
                    # and part of another. So the mean is over several looks, or it would flicker.
                    looks = self._light_looks
                    looks.append((now - self._light_from, self._light_sums))
                    seconds = sum(look[0] for look in looks)
                    window = LIGHT_WINDOW * min(self.speed, 1.0)
                    while seconds - looks[0][0] >= window:
                        seconds -= looks.popleft()[0]
                    self._light_means = {
                        i: sum(look[1][k] for look in looks) / seconds
                        for k, (i, _) in enumerate(columns.lights)
                    }
                    self._light_sums = [0.0] * len(columns.lights)
                    self._light_from = now
                self._want.clear()
                self._got.set()

            # Keep to real time: sleep while ahead, and never fall far behind
            behind = (time.monotonic() - self._origin) - now / self.speed
            if behind > LONGEST_LAG:
                self._origin += behind - LONGEST_LAG
            elif behind < -0.002:
                time.sleep(min(-behind, LONGEST_SLEEP))
        except Exception as error:  # noqa: BLE001 - an exception here would reach ngspice
            self._failure = f"KiSim could not read ngspice's results: {error}"

    def _advance(self, now: float, step: float) -> float:
        """Between two time steps, in ngspice's thread: let the chips catch up. Returns how long
        the next step may be. Must not raise."""
        if self._failure or now < self.time:
            return step
        try:
            return self._cosim.advance(now, step, self._chip_volts)
        except LogicError as error:
            self._failure = str(error)
        except Exception as error:  # noqa: BLE001 - an exception here would reach ngspice
            self._failure = f"KiSim could not run the chips: {error}"
        return step


class _Columns:
    """Where each vector sits in ngspice's per-step data, found from the first step."""

    def __init__(
        self,
        data: VecValuesAll,
        watched_nodes: list[str],
        chip_nodes: dict[str, str],
        lights: list[int],
    ):
        """`lights` are the numbers of the parts whose current is averaged."""
        names = [data.vecsa[i].contents.name.decode().lower() for i in range(data.veccount)]
        position = {name: i for i, name in enumerate(names)}
        if "time" not in position:
            raise EngineError("ngspice sent no time")
        self.time = position["time"]
        self.every = {name: i for name, i in position.items() if name != "time"}
        self.chips = {net: position[node] for net, node in chip_nodes.items()}
        currents = [(i, position.get(f"vsense{i}_0#branch")) for i in lights]
        self.lights = [(i, column) for i, column in currents if column is not None]
        self.watched = [-1 if node == "0" else position.get(node, -1) for node in watched_nodes]
