"""Solve the circuit with ngspice's shared library. Knows nothing about KiCad's API.

Use set_input(), then step(), then read(). What each part puts in the netlist, and what it
reports, comes from its kind in kisim.library.
"""

from __future__ import annotations

import collections
import ctypes
import ctypes.util
import os
import platform
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from kisim.circuit.model import Circuit, Component
from kisim.engine import native

SETTLE_LIMIT = 20  # solves per step while parts such as fuses change by themselves


class EngineError(Exception):
    """ngspice could not be loaded or could not solve the circuit."""


class Engine:
    def __init__(self, circuit: Circuit):
        self._components = circuit.components
        self._index = {component.uuid: i for i, component in enumerate(circuit.components)}
        self._nodes = nodes(circuit)

        self._states: dict[str, Any] = {}  # the input of each part that takes one
        self._results: dict[str, dict[str, float]] = {}
        self._voltages: dict[str, float] = {}
        self._spice = _ngspice()
        self._spice.load([*netlist(self._components, self._nodes), ".end"])
        self.reset()

    def reset(self) -> None:
        """Put every part that takes clicks back as it starts, such as switches open and fuses
        whole. Takes effect at the next step()."""
        for uuid, state in initial_inputs(self._components).items():
            self.set_input(uuid, state)

    def set_input(self, uuid: str, state: Any) -> None:
        """Set a part's input, such as a button's pressed state. Takes effect at the next step()."""
        i = self._index[uuid]
        self._states[uuid] = state
        component = self._components[i]
        for command in component.kind.apply_input(str(i), state, component.params):
            self._spice.command(command)

    def step(self) -> None:
        """Solve the circuit for the current inputs, and again while parts change by themselves,
        such as a fuse that blows."""
        for _ in range(SETTLE_LIMIT):
            self._spice.solve()
            self._results = {c.uuid: self._result(i, c) for i, c in enumerate(self._components)}
            self._voltages = {net: self._voltage(net) for net in self._nodes}
            changed = False
            for uuid, state in list(self._states.items()):
                component = self._components[self._index[uuid]]
                settled = component.kind.settle(state, self._results[uuid], component.params)
                if settled != state:
                    self.set_input(uuid, settled)
                    changed = True
            if not changed:
                return
        raise EngineError("the circuit does not settle: parts keep changing by themselves")

    def inputs(self) -> dict[str, Any]:
        """The input of each part that takes one, by UUID, as of the last step()."""
        return dict(self._states)

    def read(self) -> dict[str, dict[str, float]]:
        """What each part reports at the last step, by UUID: at least its voltage (v) and,
        for parts in the circuit, its current (i), as its kind defines them."""
        return self._results

    def voltages(self) -> dict[str, float]:
        """The voltage of each simulated net to ground at the last step, by net name."""
        return self._voltages

    def _result(self, i: int, component: Component) -> dict[str, float]:
        voltages = tuple(self._voltage(net) for net in component.nets)
        if component.kind.in_circuit:
            currents = tuple(
                self._spice.vector(f"vsense{i}_{j}#branch") for j in range(len(component.nets))
            )
        else:
            currents = (0.0,) * len(component.nets)
        return component.kind.results(currents, voltages, component.params)

    def _voltage(self, net: str) -> float:
        node = self._nodes[net]
        return 0.0 if node == "0" else self._spice.vector(node)


def initial_inputs(components: list[Component]) -> dict[str, Any]:
    """How each part that takes clicks starts, by UUID."""
    states = {}
    for component in components:
        state = component.kind.initial_input(component.params)
        if state is not None:
            states[component.uuid] = state
    return states


def nodes(circuit: Circuit) -> dict[str, str]:
    """The ngspice node of each net that parts in the circuit touch: 0 for ground."""
    result = {circuit.ground: "0"}
    for component in circuit.components:
        if component.kind.in_circuit:  # model.build() checked instruments' nets
            for net in component.nets:
                result.setdefault(net, f"n{len(result)}")
    return result


def netlist(components: list[Component], nodes: dict[str, str]) -> list[str]:
    """The circuit's netlist, without an analysis or .end."""
    lines = ["KiSim"]
    for i, component in enumerate(components):
        if not component.kind.in_circuit:
            continue
        # A 0 V source in series with every pin measures the current into it
        inner = []
        for j, net in enumerate(component.nets):
            lines.append(f"vsense{i}_{j} {nodes[net]} m{i}_{j} 0")
            inner.append(f"m{i}_{j}")
        lines += component.kind.spice(str(i), tuple(inner), component.params)
    return lines


class _VectorInfo(ctypes.Structure):
    _fields_ = [
        ("name", ctypes.c_char_p),
        ("type", ctypes.c_int),
        ("flags", ctypes.c_short),
        ("real", ctypes.POINTER(ctypes.c_double)),
        ("complex", ctypes.c_void_p),
        ("length", ctypes.c_int),
    ]


class VecValue(ctypes.Structure):
    """One vector's value at one time step, as ngspice sends it while it runs."""

    _fields_ = [
        ("name", ctypes.c_char_p),
        ("creal", ctypes.c_double),
        ("cimag", ctypes.c_double),
        ("is_scale", ctypes.c_bool),
        ("is_complex", ctypes.c_bool),
    ]


class VecValuesAll(ctypes.Structure):
    _fields_ = [
        ("veccount", ctypes.c_int),
        ("vecindex", ctypes.c_int),
        ("vecsa", ctypes.POINTER(ctypes.POINTER(VecValue))),
    ]


_SendChar = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_void_p)
_ControlledExit = ctypes.CFUNCTYPE(
    ctypes.c_int, ctypes.c_int, ctypes.c_bool, ctypes.c_bool, ctypes.c_int, ctypes.c_void_p
)
_SendData = ctypes.CFUNCTYPE(
    ctypes.c_int, ctypes.POINTER(VecValuesAll), ctypes.c_int, ctypes.c_int, ctypes.c_void_p
)
# ngspice only sends data to a library that also takes its initial vector list
_SendInitData = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p)
# Called for the value of each source marked external, and around each time step
_GetSource = ctypes.CFUNCTYPE(
    ctypes.c_int, ctypes.POINTER(ctypes.c_double), ctypes.c_double, ctypes.c_char_p, ctypes.c_int,
    ctypes.c_void_p,
)  # fmt: skip
_GetSync = ctypes.CFUNCTYPE(
    ctypes.c_int, ctypes.c_double, ctypes.POINTER(ctypes.c_double), ctypes.c_double, ctypes.c_int,
    ctypes.c_int, ctypes.c_int, ctypes.c_void_p,
)  # fmt: skip
_BackgroundRunning = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_bool, ctypes.c_int, ctypes.c_void_p)

HALT_TIMEOUT = 5.0  # seconds to wait for a background run to stop


class _NgSpice:
    """The shared library. It holds global state, so there is one per process."""

    def __init__(self):
        self._lib = _load_library()
        self._lib.ngGet_Vec_Info.restype = ctypes.POINTER(_VectorInfo)
        self._lib.ngSpice_running.restype = ctypes.c_bool
        # Messages come from ngspice's background thread too; appending is thread-safe
        self._messages: collections.deque[str] = collections.deque(maxlen=500)
        # Called with each time step of a background run, from ngspice's thread
        self.on_data: Callable[[VecValuesAll], None] | None = None
        # Keep references to the callbacks, or Python frees them while ngspice uses them
        self._on_message = _SendChar(self._store_message)
        self._on_exit = _ControlledExit(lambda *_: 0)
        self._on_data = _SendData(self._receive)
        self._on_init_data = _SendInitData(lambda *_: 0)
        self._on_background = _BackgroundRunning(lambda *_: 0)
        self._lib.ngSpice_Init(
            self._on_message, None, self._on_exit, self._on_data, self._on_init_data,
            self._on_background, None,
        )  # fmt: skip
        self._loaded = False
        self._on_step: Callable[[float, float], float] | None = None
        self._step_listener = native.StepListener()  # the same, for compiled code
        self._table: ctypes.Array | None = None
        self._on_sync = _GetSync(self._sync)
        self._on_source = _GetSource(self._source)

    @property
    def on_step(self) -> Callable[[float, float], float] | None:
        """Called after each accepted time step with the time and the next step's length, from
        ngspice's thread. Returns the length to take instead. Set it while ngspice is halted."""
        return self._on_step

    @on_step.setter
    def on_step(self, listener: Callable[[float, float], float] | None) -> None:
        self._on_step = listener
        compiled = native.library()
        if compiled is not None:
            new = native.StepListener(listener) if listener else native.StepListener()
            compiled.kisim_set_listener(new)
            self._step_listener = new  # Python frees the last one only now

    def follow(self, table: ctypes.Array) -> None:
        """Take the volts of sources marked external, named vx0, vx1..., from `table`, whatever
        they are at each moment. Call before loading a circuit that has them. There is no way
        back: ngspice crashes if its callbacks are taken away. Without compiled code, calling
        _sync at every step then slows any later circuit a little, but a run of KiSim's only
        ever has one circuit."""
        self._table = table  # kept, as ngspice only has its address
        compiled = native.library()
        source = self._on_source if compiled is None else compiled.kisim_source
        sync = self._on_sync if compiled is None else compiled.kisim_sync
        self._lib.ngSpice_Init_Sync(
            ctypes.cast(source, ctypes.c_void_p), None, ctypes.cast(sync, ctypes.c_void_p),
            ctypes.byref(ctypes.c_int(0)), ctypes.cast(table, ctypes.c_void_p),
        )  # fmt: skip

    def _source(self, value, _time, name, _ident, _user) -> int:
        value[0] = self._table[int(name[2:])]
        return 0

    def _sync(self, time_now, step, _old, redo, _ident, location, _user) -> int:
        listener = self._on_step
        # As kisim_sync in native/kisim.c
        if listener is not None and location == 0 and not redo:
            step[0] = listener(time_now, step[0])
        return 0

    def _store_message(self, message, _ident, _data) -> int:
        self._messages.append(message.decode(errors="replace"))
        return 0

    def _receive(self, data, _count, _ident, _user) -> int:
        listener = self.on_data
        if listener is not None:
            listener(data.contents)
        return 0

    def messages(self) -> list[str]:
        return list(self._messages)

    def run_in_background(self) -> None:
        """Run the loaded circuit's analysis in ngspice's own thread, once it has started."""
        self._messages.clear()
        self.command("bg_run")
        # The thread starts a moment later; until then running() would say it had finished
        deadline = time.monotonic() + HALT_TIMEOUT
        while not self.running() and time.monotonic() < deadline:
            if any("error" in m.lower() or "abort" in m.lower() for m in self._messages):
                return  # it failed at once; the caller sees it stopped
            time.sleep(0.001)

    def running(self) -> bool:
        return bool(self._lib.ngSpice_running())

    def halt(self) -> None:
        """Pause a background run, and wait until it has stopped."""
        if not self.running():
            return
        self.command("bg_halt")
        deadline = time.monotonic() + HALT_TIMEOUT
        while self.running():
            if time.monotonic() > deadline:
                raise EngineError("ngspice did not stop")
            time.sleep(0.001)

    def resume(self) -> None:
        """Carry on a halted background run, once it has started again."""
        self.command("bg_resume")
        deadline = time.monotonic() + HALT_TIMEOUT
        while not self.running() and time.monotonic() < deadline:
            if any("abort" in m.lower() for m in self._messages):
                return
            time.sleep(0.001)

    def command(self, text: str) -> None:
        self._lib.ngSpice_Command(text.encode())

    def load(self, netlist: list[str]) -> None:
        self.halt()
        if self._loaded:
            self.command("remcirc")
        self._messages.clear()
        lines = (ctypes.c_char_p * (len(netlist) + 1))(*(line.encode() for line in netlist), None)
        self._loaded = self._lib.ngSpice_Circ(lines) == 0
        if not self._loaded:
            raise EngineError("ngspice rejected the circuit:\n" + "\n".join(self._messages))

    def solve(self) -> None:
        self.command("destroy all")
        self._messages.clear()
        self.command("op")
        # ngspice retries with other methods, so earlier warnings do not mean it failed
        if any("aborted" in message for message in self._messages):
            raise EngineError(
                "ngspice could not solve the circuit. Look for unconnected parts or shorted"
                " voltage sources."
            )

    def vector(self, name: str) -> float:
        info = self._lib.ngGet_Vec_Info(name.encode())
        if not info or not info.contents.real or info.contents.length < 1:
            raise EngineError(f"ngspice returned no result for {name}")
        return info.contents.real[info.contents.length - 1]


_instance: _NgSpice | None = None


def _ngspice() -> _NgSpice:
    global _instance
    if _instance is None:
        _instance = _NgSpice()
    return _instance


def _load_library() -> ctypes.CDLL:
    """KiCad ships ngspice for its own simulator, so there is nothing extra to install."""
    names = {
        "Windows": ["ngspice.dll", "libngspice-0.dll"],
        "Darwin": [
            "/Applications/KiCad/KiCad.app/Contents/PlugIns/sim/libngspice.0.dylib",
            "libngspice.0.dylib",
        ],
    }.get(platform.system(), ["libngspice.so.0", "libngspice.so"])

    if platform.system() == "Windows":
        root = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "KiCad"
        names = [
            str(path) for path in sorted(root.glob("*/bin/*ngspice*.dll"), reverse=True)
        ] + names

    found = ctypes.util.find_library("ngspice")
    for name in [os.environ.get("KISIM_NGSPICE"), *names, found]:
        if name:
            try:
                return ctypes.CDLL(name)
            except OSError:
                continue
    raise EngineError("Cannot find the ngspice library. Set KISIM_NGSPICE to its path.")
