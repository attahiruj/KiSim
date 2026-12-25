"""Puts a simulated processor into a circuit: any Cpu, as the Model of its part.

The processor runs in stretches, each up to the next thing that happens in the circuit or on
another chip, or to the first pin it changes itself. So a pin changes at its exact clock cycle,
and an input is seen as it was at the start of the stretch.
"""

from __future__ import annotations

from collections.abc import Callable

from kisim.logic.model import Model
from kisim.logic.whole_bytes import i2c_devices, spi_devices
from kisim.mcu import program as programs
from kisim.mcu.cpu import BYTE_SENT, CRASHED, PIN_CHANGED, STOPPED, Cpu, CpuError
from kisim.mcu.program import Program

LOOK_EVERY = 1e-3  # simulated seconds between looks at what is on the buses
RESET, REFERENCE = "RESET", "AREF"  # pins with a job of their own, if the chip has them


class McuModel(Model):
    """Its params have "program", its Program, "cpu", which makes a Cpu, and "pull_up", ohms."""

    params: dict

    def start(self) -> None:
        self._program: Program = self.params["program"]
        self._make: Callable[[], Cpu] = self.params["cpu"]
        self._cpu: Cpu | None = None
        self._loads: int | None = None
        self._image = None
        self._timing: set[str] = set()  # pins whose every edge the processor is told the time of
        self._looked: float | None = None  # when it last did, at what is on the buses
        self._held = False  # its reset pin is low
        self._debugger = None  # the Server that has a hold on it
        self._resets = 0  # it has asked for
        self.time = self.now  # how far it has run, for the scheduler
        self._started, self._start_cycle = self.time, 0
        self._told: list[float | None] = []  # each wired pin's volts when last passed on
        self._powered: tuple[float, float] | None = None
        self._readable = [p for n, p in self.pins.items() if n not in (RESET, REFERENCE)]
        self._wired = [p for p in self._readable if p.connected]
        if RESET in self.pins:
            self.pins[RESET].pull(up=self.params["pull_up"])
        self.run_beside(self)

    def stop(self) -> None:
        if self._cpu is not None:
            self._cpu.close()
            self._cpu = None
        self._program.state = "No power" if self._program.image else programs.NO_PROGRAM

    # --- For the scheduler

    def run(self, until: float) -> None:
        """Run from self.time to `until`, or to the first change to a pin, which then happens
        as an event at its time."""
        program = self._program
        if program.loads != self._loads:
            self._begin()
        if self._cpu is None:
            self.time = until
            return
        if program.debugger is not None or self._debugger is not None:
            self._debug()
        reset = self.pins.get(RESET)
        if reset is not None and reset.connected and not reset.high:
            if not self._held:
                self._held = True
                self._restart()
                program.state = "Held in reset"
            self.time = until
            return
        if self._held:
            self._held = False
            self._count_from(self.time)
            program.state = "Running"
        cpu = self._cpu
        self._sense(cpu)
        while program.typed:
            data = program.typed.popleft()
            taken = cpu.receive(data)
            if taken < len(data):
                program.typed.appendleft(data[taken:])
                break
        if self._looked is None or self.now >= self._looked + LOOK_EVERY:
            self._looked = self.now
            cpu.send_whole(self._on_i2c() is not None, self._on_spi() is not None)
        target = self._start_cycle + round((until - self._started) * cpu.hertz)
        result = cpu.run(target)
        self.time = max(self._time_of(cpu.cycles), self.time)
        if sent := cpu.sent():
            program.sent.append(sent)
        if result == PIN_CHANGED:
            changes = list(cpu.changed_pins())
            self.after(self.time - self.now, lambda: self._apply(changes))
        elif result == BYTE_SENT:
            self.after(self.time - self.now, lambda: self._pass_on(cpu))
        elif result == STOPPED:
            program.state = f"Stopped at {cpu.where()} by the debugger"
        elif result == CRASHED:
            program.state = f"Crashed at {cpu.where()}"
            cpu.close()
            self._cpu = None
        else:
            self.time = max(self.time, until)

    # --- Inside

    def _begin(self) -> None:
        """A program was loaded, or a reset asked for."""
        program = self._program
        self._loads = program.loads
        if program.image is None:
            return
        if self._cpu is not None and program.image is self._image:
            self._restart()
            return
        self._image = program.image
        if self._cpu is not None:
            self._cpu.close()
            self._cpu = None
        self._let_go()
        try:
            self._cpu = self._make()
            self._cpu.load(self._image)
            self._cpu.leave_alone(p.name for p in self._readable if not p.connected)
        except CpuError as error:
            self._cpu = None
            program.state = f"Cannot run: {error}"
            return
        for pin in self._wired:
            if pin.name in self._cpu.timed_pins and pin.name not in self._timing:
                self._timing.add(pin.name)
                pin.watch(lambda high, name=pin.name: self._edge(name, high))
        self._powered = self._looked = None  # so that it is told everything
        self._count_from(self.time)
        program.state = "Running"

    def _debug(self) -> None:
        program, cpu = self._program, self._cpu
        server = program.debugger
        if server is not self._debugger:
            if server is None:  # closed, whatever GDB was doing
                cpu.break_at(())
                if cpu.halted:
                    cpu.go()
            else:
                self._resets = server.resets
            self._debugger = server
        if server is not None:
            server.serve(cpu)
            if server.resets != self._resets:
                self._resets = server.resets
                self._restart()
        if not self._held:
            stopped = program.state.startswith("Stopped")
            if cpu.halted and not stopped:
                program.state = f"Stopped at {cpu.where()} by the debugger"
            elif stopped and not cpu.halted:
                program.state = "Running"

    def _restart(self) -> None:
        self._cpu.reset()
        self._let_go()
        self._count_from(self.time)

    def _let_go(self) -> None:
        def release() -> None:
            for pin in self._readable:
                pin.pull()
                pin.release()
                self._sense_alone(pin)

        self.after(max(self.time - self.now, 0.0), release)

    def _count_from(self, time: float) -> None:
        self._started, self._start_cycle = time, self._cpu.cycles

    def _time_of(self, cycle: int) -> float:
        return self._started + (cycle - self._start_cycle) / self._cpu.hertz

    def _edge(self, name: str, high: bool) -> None:
        if self._cpu is not None:
            ran = round((self.now - self._started) * self._cpu.hertz)
            self._cpu.edge(name, high, self._start_cycle + ran)

    def _on_i2c(self):
        pins = [self.pins.get(name) for name in self._cpu.i2c_pins or ()]
        return i2c_devices(*pins) if pins and None not in pins else None

    def _on_spi(self):
        pins = [self.pins.get(name) for name in self._cpu.spi_pins or ()]
        return spi_devices(*pins) if pins and None not in pins else None

    def _pass_on(self, cpu: Cpu) -> None:
        """Give a byte it sent whole to the devices on that bus."""
        if cpu is not self._cpu:
            return
        by_spi, byte = cpu.whole_byte()
        if not by_spi:
            for device in self._on_i2c() or ():
                device.take(byte)
            return
        back = [device.swap(byte) for device in self._on_spi() or ()]
        at_rest = 0xFF if self.pins[cpu.spi_pins[2]].high else 0
        cpu.answer(next((sent for sent in back if sent is not None), at_rest))

    def _sense(self, cpu: Cpu) -> None:
        """Tell it what changed since it last ran. This is done at every step, so it is quick."""
        reference = self.pins.get(REFERENCE)
        power = (self.supply, reference.volts if reference is not None else self.supply)
        if power != self._powered:
            self._powered = power
            self._told = [None] * len(self._wired)  # what is high depends on the supply
            cpu.power(*power)
        told = self._told
        for i, pin in enumerate(self._wired):
            volts = pin.volts
            if volts != told[i]:
                told[i] = volts
                cpu.sense(pin.name, pin.high, volts)

    def _apply(self, changes) -> None:
        for name, driven, pulled in changes:
            pin = self.pins.get(name)
            if pin is None:
                continue
            pin.pull(up=self.params["pull_up"] if pulled else None)
            if driven is None:
                pin.release()
            else:
                pin.drive(driven)
            self._sense_alone(pin)

    def _sense_alone(self, pin) -> None:
        """A pin that is not wired is at what the chip itself does to it."""
        if not pin.connected:
            pin.sense(self.supply if pin.up else 0.0, self.supply)
            if self._cpu is not None:
                self._cpu.sense(pin.name, pin.high, pin.volts)
