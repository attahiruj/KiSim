"""Start, stop and the main loop."""

from __future__ import annotations

import collections
import contextlib
import dataclasses
import re
import signal
import sys
import time
import uuid as uuid_module
from pathlib import Path
from typing import Any

from kipy.errors import ApiError, ConnectionError

from kisim.circuit import convert, model, units
from kisim.circuit.quantity import Quantity
from kisim.engine import Engine, EngineError
from kisim.engine.cosim import has_chips
from kisim.engine.ngspice import initial_inputs
from kisim.engine.transient import TransientEngine, step_for
from kisim.kicad import link, symbols
from kisim.kicad.view import View, drop_leftover_commit
from kisim.scope import channels as scope_channels
from kisim.scope import settings as scope_settings
from kisim.scope.analysis import DIVISIONS_X
from kisim.session import run_settings, state
from kisim.session.programs import Programs
from kisim.ui.panel import Panel
from kisim.ui.scope import ScopeWindow
from kisim.ui.taps import NEAR, Mouse, Taps

TICK = 0.05  # seconds between checks for a click
QUICK_TICK = 0.008  # the same just after a mouse click, and while a button is being tapped
QUICK_FOR = 0.1  # seconds of quick ticks after a click: KiCad needs a moment to select
BODY = "body"  # what is being tapped, when it is a part itself rather than its buttons
RIGHT_CLICK = 0.5  # seconds after a right click in which a selection is taken to be its doing
AFTER_MENU = 0.3  # seconds for KiCad to act on a click in its menu, such as by opening a window
GIVE_UP_AFTER = 10.0  # seconds without an answer before deciding KiCad has closed
CLICK = 0.3  # seconds a mouse button is down for a click, at most: longer is a hold or a drag
SELECTING = 0.06  # seconds KiCad gets to select what was clicked, once the button is up
REDRAW_EVERY = 0.2  # seconds between redraws of changing parts while running over time
REDRAW_FOR = 0.08  # seconds of them in a row before looking for a click again
STEPS_PER_SCREEN = 500  # at least, across a scope's screen
# The same with chips, which cost time at every step. Their edges are exact whatever the steps,
# and ngspice takes smaller ones by itself where a signal bends
STEPS_WITH_CHIPS = 200
SHORTEST_HISTORY = 0.01  # seconds of recording kept at least
PRESSED = 0.4  # seconds a clicked push button stays down
SHORT_PRESS = 0.1  # the same, when it is to be pressed again
BETWEEN_PRESSES = 0.08  # seconds it is up in between
READY = "Ready: press \u25b6 to start"  # shown while a run started paused waits
PAUSED = "Paused: press \u25b6 to go on"
BUSY = "KiCad has a window open.\nClose it to use the parts again."
LOOK_EVERY = 0.3  # seconds between looks for a setting typed into KiCad's own editor
REFUSED_FOR = 6.0  # seconds to say what was wrong with one
BUSY_AFTER = 1.0  # seconds of KiCad refusing before saying so; a drag may take as long


class App:
    def __init__(self, schematic):
        self._schematic = schematic
        self._file = link.schematic_path(schematic)
        self.state_path = state.path_for(self._file)

        snapshot = link.read(schematic)
        additions = convert.missing_fields(snapshot.parts)
        if additions:
            # Check the whole circuit first, so a schematic that still cannot run is not touched
            model.build(_with_fields(snapshot.parts, additions))
            drop_leftover_commit(schematic)  # a crashed KiSim's commit would block this one
            link.add_fields(schematic, additions)
            snapshot = link.read(schematic)
        self._circuit = model.build(snapshot.parts)
        self._nets = snapshot.nets
        self._components = {component.uuid: component for component in self._circuit.components}
        self._scope_parts = [c for c in self._circuit.components if c.kind.captures]
        # Each scope's channels: its wired inputs, or else the probes on the schematic
        self._scope_sources = {}
        watch: list[str] = []
        for scope in self._scope_parts:
            found, left_out = scope_channels.sources(scope, self._circuit)
            self._scope_sources[scope.uuid] = found
            watch += [net for net in scope_channels.watched(found) if net not in watch]
            if left_out:
                print(
                    f"KiSim: {scope.reference} shows the first {scope_channels.MAX_CHANNELS}"
                    f" probes; {left_out} more are not shown",
                    file=sys.stderr,
                )
        self._scope_settings = {
            c.uuid: scope_settings.load(self._scope_key(c)) for c in self._scope_parts
        }
        self._programs = Programs(self._circuit.components, self._file.parent)
        self._steps_per_screen = STEPS_WITH_CHIPS if has_chips(self._circuit) else STEPS_PER_SCREEN
        self._run_settings = run_settings.load(str(self._file))
        if self._circuit.timed:
            self._engine = TransientEngine(
                self._circuit, self._chosen_step(), self._run_settings.engine_speed, watch=watch
            )
        else:
            self._engine = Engine(self._circuit)
        self._scopes: dict[str, ScopeWindow] = {}
        self._panel: Panel | None = None
        self._failure = ""  # why the circuit cannot be simulated any more, shown in the panel
        self._own_pause = False  # paused, when the state file that says so cannot be written
        self._unsolved = False  # inputs were changed while paused
        self._redrawn_at = 0.0
        self._to_show: collections.deque[str] = collections.deque()  # parts still to be redrawn
        # The state of each part that takes clicks, such as whether a button is pressed
        self._inputs = initial_inputs(self._circuit.components)
        self._parts: dict[str, dict] = {}
        self._voltages: dict[str, float] = {}
        self._probed: str | None = None  # UUID of the part or wire last clicked to probe it
        self._solve()

        self._view = View(schematic, self._circuit.components)
        self._session = str(uuid_module.uuid4())
        self._state_written = False
        self._saved_at = 0
        self._stopping = False
        self._undrawn = False  # the view was stopped to clean the file, and is to start again
        self._restarting = False  # the panel's Restart was clicked
        self._ready = False  # started paused, and not yet played
        self._mouse = Mouse()
        self._pressed = False  # whether its left button was down at the last look
        self._taps: Taps | None = None  # while a part or one of its buttons is being tapped
        self._busy_since: float | None = None  # when KiCad began to refuse, if it does
        # That part's UUID, and what of it: BODY, or -1 or 1 for a button, or 0 for its value
        self._tapped: tuple[str, int | str] | None = None
        self._presses: dict[str, _Press] = {}  # push buttons that are down, or about to be
        self._acted = False  # whether the click that began the taps has had its effect
        self._right_until = 0.0
        self._down_since: float | None = None  # when the left button went down, while it is
        self._up_at = 0.0  # when it last came up
        self._left_alone: str | None = None  # selected by a right click, for KiCad's menu
        self._right_at = (0, 0)  # where on the screen that was
        self._left_since: tuple[float, bool] | None = None  # see _after_menu()
        self._root = None  # the panel's Tk root, once there is one
        self._setting: tuple[str, int] | None = None  # the part and row of a setting clicked last
        self._looked_at = 0.0  # when KiCad was last asked for settings typed there
        self._refused = ("", 0.0)  # what was wrong with one, and until when to say so
        self._quick_until = 0.0

    def run(self) -> None:
        """Simulate until stopped or until KiCad closes."""
        for name in ("SIGINT", "SIGTERM"):
            signal.signal(getattr(signal, name), lambda *_: setattr(self, "_stopping", True))

        self._patiently(lambda: self._view.start(self._parts))
        panel = None
        try:
            self._saved_at = _modified_time(self._file)
            self._write_state(running=True)
            if self._run_settings.start_paused:
                self._wait_for_play()
            panel = self._panel = Panel(
                on_pause=self._toggle_pause,
                on_stop=lambda: setattr(self, "_stopping", True),
                on_restart=lambda: setattr(self, "_restarting", True),
                settings=self._run_settings,
                on_settings=self._settings_changed,
                timed=self._circuit.timed,
                current_step=lambda: self._engine.max_step if self._circuit.timed else 0.0,
            )
            self._root = panel.root
            if self._circuit.timed:
                # ngspice's thread needs Python for every step; let it in often
                sys.setswitchinterval(0.0005)
                self._open_scopes(panel.root)
                self._programs.open(panel.root)
                self._engine.start()
                if self._ready:
                    self._engine.pause()  # at once, rather than at the first tick
            while not self._stopping and not self._asked_to_stop():
                if self._restarting:
                    self._patiently(self.restart)
                self._patiently(self._tick, tries=1)
                self._update_scopes()
                self._programs.update(time.monotonic())
                paused = self._paused
                if self._ready and not paused:
                    self._ready = False  # played
                panel.update(paused, self._message(paused))
                self._wait()
            self._close_scopes()
            self._programs.close()
            panel.close()
            if self._is_replaced():
                return  # the newer KiSim has already cleaned up
            self._patiently(self._view.stop)
            self._finish()
        except ConnectionError:
            pass  # KiCad closed, and took the unsaved live values with it
        except Exception:
            with contextlib.suppress(Exception):  # the first error is the one to report
                self._patiently(self._view.stop)
            raise
        finally:
            self._close_scopes()
            self._programs.close()
            self._mouse.close()
            if self._taps is not None:
                self._taps.close()
            if self._circuit.timed:
                self._engine.stop()
            if panel is not None:
                panel.close()
            if not self._is_replaced():
                self._write_state(running=False)

    def _tick(self) -> None:
        paused = self._paused
        if self._circuit.timed:
            self._follow_pause(paused)
        if self._undrawn:
            self._view.stop()  # what is left of it to do, if any
            self._view.start(self._parts)
            self._undrawn = False
        if self._unsolved and not paused:
            self._solve()
        if self._taps is not None:
            self._follow_taps()
        self._follow_presses()
        picked = link.selection(self._schematic)
        clicked = link.name_of(picked)
        if clicked in self._components or clicked in self._nets:
            self._probed = clicked  # probing only reads, so it works while paused too
        if clicked != self._left_alone:
            by_menu = clicked in self._components and time.monotonic() < self._right_until
            self._left_alone = clicked if by_menu else None
            self._left_since = None
        elif clicked is not None:
            clicked = self._after_menu(clicked)
        part = clicked if clicked != self._left_alone else None
        control = self._view.control(clicked)
        if clicked is not None:
            self._setting = (control[0], control[2]) if control and not control[1] else None
        if self._setting:
            self._probed = self._setting[0]
        # KiCad keeps what KiSim does nothing with: it stays selected, its text can be changed in
        # the Properties panel, and a double click opens KiCad's editor
        if self._takes_clicks(part):
            new = self._count_taps(clicked, BODY)
            # Lock it before all else: a second click a tenth of a second later must not open its
            # Properties. Then clear the selection, so that clicking it again registers
            self._view.lock(clicked, picked)
            self._schematic.clear_selection()
            if new:
                self._acted = True
                self._click(clicked)
        elif part in self._scopes or part in self._programs:
            self._schematic.clear_selection()  # so that clicking it again registers
            if part in self._scopes:
                self._scopes[part].show()
            self._programs.show(part)
        elif control is not None and control[1]:
            # One of an adjustable part's buttons
            uuid, steps, row = control
            new = self._count_taps(uuid, (steps, row))
            self._schematic.clear_selection()
            self._probed = uuid
            try:
                self._view.shield(uuid)
            except ApiError as error:
                if not link.is_busy(error):
                    raise  # else the step still counts; the next show() finishes the shield
            if new:
                self._acted = True
                self._adjust(uuid, steps, row)
        elif self._circuit.timed and not paused and not self._failure:
            self._solve()  # values change by themselves over time
        if self._is_clicking():
            return  # the next tick, moments later, redraws
        self._take_typed(time.monotonic() - self._looked_at > LOOK_EVERY)
        if self._circuit.timed:
            self._engine.capture.keep = max(
                [scope.history() for scope in self._scopes.values()] + [SHORTEST_HISTORY]
            )
        if not self._redraw():
            return
        if self._was_saved():
            self._clean_saved_file()

    def _redraw(self) -> bool:
        """Show what changed, but not for long: displays can take KiCad a tenth of a second each,
        and clicks wait meanwhile. Later calls go on with the rest. Whether all of it is shown."""
        now = time.monotonic()
        if not self._to_show:
            if self._circuit.timed and now - self._redrawn_at < REDRAW_EVERY:
                return False  # redrawing parts costs KiCad time; a few times a second is plenty
            self._redrawn_at = now
            self._to_show.extend(self._parts)
        while self._to_show:
            if self._is_clicking() or time.monotonic() - now > REDRAW_FOR:
                return False
            uuid = self._to_show[0]
            self._view.show(uuid, self._parts[uuid])
            self._to_show.popleft()
        return True

    def _is_clicking(self) -> bool:
        """Whether the user is in the middle of a click that KiCad may select something for. A
        redraw should wait for that: see link.update_items() for what could go wrong. What is
        being tapped already is out of KiCad's reach, so it does not count."""
        if self._taps is not None:
            return False
        now, state = time.monotonic(), self._mouse.read()
        if state is not None and state[2]:
            if self._down_since is None:
                self._down_since = now
            return now - self._down_since < CLICK
        if self._down_since is not None:
            self._down_since, self._up_at = None, now
        return now - self._up_at < SELECTING

    def _after_menu(self, uuid: str) -> str | None:
        """What to take as clicked while `uuid` is still selected from a right click. KiCad keeps
        it selected once its menu has closed, so a left click on it changes nothing there: only
        the mouse shows it. A click where the right click was is one on the part. One elsewhere
        may have been in the menu or beside it, so it only ends the selection."""
        if self._left_since is None or time.monotonic() - self._left_since[0] < AFTER_MENU:
            return uuid
        on_part = self._left_since[1]
        self._left_alone = self._left_since = None
        if on_part:
            return uuid
        self._schematic.clear_selection()
        return None

    def _count_taps(self, uuid: str, what: tuple[int, int] | str) -> bool:
        """KiCad reported a click on a part or one of its buttons. Count further taps here from
        now on, as KiCad must not get them: it would open an editor. Returns whether this click
        is a new one, rather than a tap that is counted already."""
        before = self._tapped
        if self._taps is not None and before == (uuid, what):
            if self._taps.sees and self._acted:
                return False
            if not self._acted:
                return True  # KiCad was too busy to finish with it at the last tick
        # First of all, as the second tap may be on its way
        taps, self._taps, self._tapped = self._taps, Taps(), (uuid, what)
        self._acted = False
        if taps is not None:
            taps.close()
            if (before[0], before[1] == BODY) != (uuid, what == BODY):
                self._release(*before)
        return True

    def _release(self, uuid: str, what: tuple[int, int] | str) -> None:
        """Let KiCad have clicks on a part or its buttons again."""
        if what == BODY:
            self._view.unlock(uuid)
        else:
            self._view.unshield(uuid)

    def _takes_clicks(self, uuid: str | None) -> bool:
        return uuid in self._inputs and self._components[uuid].kind.clickable

    def _click(self, uuid: str, times: int = 1) -> None:
        """Click a part, such as a switch, as many `times`."""
        if self._components[uuid].kind.springs_back(self._components[uuid].params):
            press = self._presses.setdefault(uuid, _Press())
            press.waiting += times
            if press.down:
                press.until = min(press.until, time.monotonic() + SHORT_PRESS)
            self._follow_presses()
            return
        for _ in range(times):
            self._inputs[uuid] = self._components[uuid].kind.click(self._inputs[uuid])
        self._changed(uuid)

    def _follow_presses(self) -> None:
        """Press push buttons that were clicked, and let them come up again: after PRESSED, or
        once the mouse button does if it is held down after a first click. While paused they stay
        down, so that the circuit sees the press once it goes on."""
        now, paused = time.monotonic(), self._paused
        for uuid, press in list(self._presses.items()):
            if press.down and paused:
                press.until = now + PRESSED
            held = self._tapped == (uuid, BODY) and self._taps is not None and self._taps.held
            if now < press.until or (press.down and held and not press.waiting):
                continue
            component = self._components[uuid]
            up = component.kind.initial_input(component.params)
            if press.down:
                press.down, press.until = False, now + BETWEEN_PRESSES
                self._inputs[uuid] = up
            elif press.waiting:
                press.waiting -= 1
                press.down = True
                press.until = now + (SHORT_PRESS if press.waiting else PRESSED)
                self._inputs[uuid] = component.kind.click(up)
            else:
                del self._presses[uuid]
                continue
            self._redrawn_at = 0.0  # show it at the end of this tick, first of all
            self._to_show.appendleft(uuid)
            self._changed(uuid)

    def _follow_taps(self) -> None:
        """Do what is being tapped once more for each further tap: click the part, or step its
        value. When the taps are over, KiCad gets its clicks again."""
        uuid, what = self._tapped
        over = self._taps.over  # before taking, so that no last tap is missed
        count = self._taps.take()
        if count:
            if what == BODY:
                self._click(uuid, count)
            else:
                self._adjust(uuid, what[0] * count, what[1])
        if over:
            self._release(uuid, what)
            self._taps = self._tapped = None

    def _adjust(self, uuid: str, steps: int, row: int) -> None:
        """Step one of an adjustable part's settings, and show it at once, even between redraws."""
        try:
            self._take_typed()  # so that the step is from there
        except ApiError as error:
            if not link.is_busy(error):
                raise  # else the step counts all the same
        component = self._components[uuid]
        self._inputs[uuid] = component.kind.adjust(self._row(uuid, row), steps, component.params)
        self._changed(uuid)
        self._view.show(uuid, self._parts[uuid])

    def _typed(self, uuid: str, row: int, value: float) -> None:
        """Set one of a part's settings to a value that was typed."""
        component = self._components[uuid]
        state = self._row(uuid, row)
        self._inputs[uuid] = component.kind.with_value(state, value, component.params)
        self._changed(uuid)  # the next tick shows it

    def _row(self, uuid: str, row: int) -> Any:
        """An adjustable part's input, as one of its rows of buttons is to be given it."""
        component = self._components[uuid]
        return component.kind.rows(self._inputs[uuid], component.params)[row]

    def _quantity(self, uuid: str, row: int) -> Quantity:
        """What a row of an adjustable part's buttons is for."""
        component = self._components[uuid]
        return component.kind.quantity(self._row(uuid, row), component.params)

    def _take_typed(self, look: bool = True) -> None:
        """Use the settings that were typed into KiCad's own field editor or Properties panel."""
        found = self._view.typed(look)
        if look:
            # Only now: while its editor is open KiCad refuses this, though it still tells what is
            # selected, so every tick must ask for KiSim to know
            self._looked_at = time.monotonic()
        for (uuid, row), text in found.items():
            component, quantity = self._components[uuid], self._quantity(uuid, row)
            # Its unit, as it stands beside the number
            unit = quantity.shown(component.kind.value(self._row(uuid, row), component.params))[1]
            try:
                value = quantity.read(text, unit)
            except ValueError as error:
                message = f"{component.reference}: {error}"
                self._refused = (message, time.monotonic() + REFUSED_FOR)
            else:
                self._typed(uuid, row, value)

    def _wait(self) -> None:
        """Wait for the next tick, which comes sooner after a mouse click. Meanwhile KiSim's own
        windows go on: a scope needs more than a tick's rate to look and feel smooth."""
        end = time.monotonic() + (QUICK_TICK if self._taps is not None else TICK)
        while (now := time.monotonic()) < end and not (self._stopping or self._restarting):
            self._is_clicking()  # notes when the button goes down and up
            state = self._mouse.read()
            if state is not None and self._mouse.right:
                self._right_until, self._right_at = now + RIGHT_CLICK, state[:2]
            if state is not None and state[2] and not self._pressed:
                with contextlib.suppress(ApiError, ConnectionError):
                    self._view.expect_click()
            self._pressed = state is not None and state[2]
            if self._pressed:
                if self._left_alone is not None:
                    apart = max(abs(a - b) for a, b in zip(state[:2], self._right_at))
                    self._left_since = (now, apart <= NEAR)
                self._quick_until = now + QUICK_FOR  # counts from when the button comes up
            elif now < self._quick_until:
                end = min(end, now + QUICK_TICK)
                time.sleep(QUICK_TICK)
                return
            self._update_scopes()
            if self._panel is not None:
                self._panel.serve()
            time.sleep(min(QUICK_TICK, max(end - time.monotonic(), 0)))

    def _update_scopes(self) -> None:
        now = time.monotonic()
        for scope in self._scopes.values():
            scope.update(now)

    def _changed(self, uuid: str) -> None:
        """Put a part's new input into the simulation, and show the result. While paused, only the
        part itself changes: the circuit answers once it goes on."""
        self._engine.set_input(uuid, self._inputs[uuid])
        if self._paused:
            self._parts[uuid] = {**self._parts[uuid], "input": self._inputs[uuid]}
            self._unsolved = True
        else:
            self._solve()
        self._write_state(running=True)

    def restart(self) -> None:
        """Start the simulation again, as if Start had just been clicked: from time 0, with every
        part that takes clicks as it starts, such as switches open and fuses whole, and running
        even if it was paused, unless the settings say to start paused. Scopes stay open, with
        their settings."""
        self._restarting = False
        if self._run_settings.start_paused:
            self._wait_for_play()
        elif self._paused:
            self._toggle_pause()
        self._engine.reset()
        if self._ready and self._circuit.timed:
            self._engine.pause()
        self._inputs = initial_inputs(self._circuit.components)
        self._presses = {}
        self._failure = ""
        self._solve()
        self._redrawn_at = 0.0  # the next tick shows it
        self._to_show.clear()
        self._write_state(running=True)

    def probe_reading(self) -> str:
        """What the part or wire last clicked measures, such as "R1: 2.98 V  9.03 mA"."""
        if self._probed in self._components:
            component = self._components[self._probed]
            values = self._parts.get(self._probed, {})
            return f"{component.reference}: {units.reading(values, 'vi')}"
        net = self._nets.get(self._probed)
        if net is None:
            return ""
        if net not in self._voltages:
            return f"{net}: not simulated"
        return f"{net}: {units.si(self._voltages[net], 'V')}"

    def _wait_for_play(self) -> None:
        """Pause, to wait for the play button, as the settings ask a fresh start to."""
        if not self._paused:
            self._toggle_pause()
        self._ready = True

    @property
    def _paused(self) -> bool:
        return self._own_pause or (self._state_written and state.is_paused(self.state_path))

    def _toggle_pause(self) -> None:
        try:
            if (
                not self._own_pause
                and self._state_written
                and state.toggle_pause(self.state_path) is not None
            ):
                return
        except OSError:
            pass
        self._own_pause = not self._own_pause  # a read-only project has no state file

    def _message(self, paused: bool) -> str:
        """What the floating window says under its icons."""
        if self._busy_since and self._setting:
            quantity = self._quantity(*self._setting)  # KiCad's editor for it is open
            name = self._components[self._setting[0]].reference
            return f"{name}: type its {quantity.name},\n{quantity.limits()}"
        if self._busy_since and time.monotonic() - self._busy_since > BUSY_AFTER:
            return BUSY
        if time.monotonic() < self._refused[1]:
            return self._refused[0]
        text = self._failure or self.probe_reading() or self._programs.notice()
        if not paused:
            return text
        if self._failure or not text:
            return text or (READY if self._ready else PAUSED)
        return f"{text}\n{READY if self._ready else PAUSED}"

    def _settings_changed(self, name: str) -> None:
        """The floater changed a run setting: keep it, and put it into the running simulation.
        A new speed applies at once; a new step restarts from 0 s, keeping the inputs."""
        run_settings.save(str(self._file), self._run_settings)
        if not self._circuit.timed:
            return
        if name == "speed":
            self._engine.set_speed(self._run_settings.engine_speed)
        elif name == "step":
            self._engine.restart(self._chosen_step())
            self._failure = ""

    def _chosen_step(self) -> float:
        """The largest step: as set in the floater, or else small enough for the circuit and
        for every scope's time base."""
        if self._run_settings.step:
            return self._run_settings.step
        finest = min(
            (
                s.time_per_div * DIVISIONS_X / self._steps_per_screen
                for s in self._scope_settings.values()
            ),
            default=None,
        )
        return step_for(self._circuit, finest)

    # --- Running over time

    def _scope_key(self, component) -> str:
        return f"{self._file}#{component.reference}"

    def _open_scopes(self, root) -> None:
        engine = self._engine
        for component in self._scope_parts:
            sources = self._scope_sources[component.uuid]
            settings = self._scope_settings[component.uuid]
            what = "inputs" if component.nets else "probes"

            def changed(settings, component=component):
                scope_settings.save(self._scope_key(component), settings)
                if component.uuid not in self._scopes or self._run_settings.step:
                    return  # it is being closed, or the step was chosen by hand
                if not settings.running:
                    return  # a held screen zooms what was recorded; no need for smaller steps
                if engine.ensure_step(settings.time_per_div * DIVISIONS_X / self._steps_per_screen):
                    print(
                        f"KiSim: restarted the simulation with smaller steps for"
                        f" {component.reference}'s time base",
                        file=sys.stderr,
                    )
                    self._failure = ""

            self._scopes[component.uuid] = ScopeWindow(
                root,
                f"{component.reference} — KiSim oscilloscope ({what})",
                sources,
                settings,
                record=lambda since: engine.capture.record(since),
                clock=lambda: engine.time,
                status=self._time_status,
                on_change=changed,
                probes=not component.nets,
            )

    def _close_scopes(self) -> None:
        closing, self._scopes = self._scopes, {}
        for scope in closing.values():
            scope.close()

    def _follow_pause(self, paused: bool) -> None:
        if paused and not self._engine.paused:
            self._engine.pause()
        elif not paused and self._engine.paused:
            self._engine.resume()

    def _time_status(self) -> str:
        engine = self._engine
        text = f"t = {units.si(engine.time, 's')}"
        if self._failure:
            return f"{text}   stopped"
        if engine.paused:
            return f"{text}   paused"
        rate = engine.rate()
        if rate is not None:
            text += f"   {rate:.2g}× real time"
        return f"{text}\nsteps up to {units.si(engine.max_step, 's')}"

    def _finish(self) -> None:
        """Once the schematic is as it was: keep the programs chosen, and clean its file."""
        edited = self._patiently(self._schematic.is_document_modified)
        self._patiently(self._keep_programs)
        if self._was_saved() and not edited:
            self._patiently(self._schematic.save)

    def _keep_programs(self) -> None:
        """Write the programs chosen during the run to their symbols. Only while the view is
        stopped, as dropping its live values would drop this too."""
        chosen = self._programs.to_keep()
        if chosen:
            link.set_fields(self._schematic, chosen, "KiSim: choose program")
            self._programs.kept()

    def _solve(self) -> None:
        self._unsolved = False
        try:
            self._engine.step()
        except EngineError as error:
            if not self._parts:
                raise  # it never worked, so there is nothing to show
            # Keep the run, so that Stop still restores the schematic, and say why it stopped
            what = "Simulation stopped" if self._circuit.timed else "Cannot solve the circuit"
            self._failure = f"{what}: {str(error).splitlines()[0].rstrip(':')}"
            print(f"KiSim: {error}", file=sys.stderr)
            return
        if not self._circuit.timed:
            self._failure = ""  # a click can put right what an earlier one broke
        self._inputs.update(self._engine.inputs())  # parts such as fuses change by themselves
        self._parts = {uuid: dict(values) for uuid, values in self._engine.read().items()}
        self._voltages = dict(self._engine.voltages())
        for uuid, value in self._inputs.items():
            self._parts[uuid]["input"] = value

    def _was_saved(self) -> bool:
        """Whether KiCad has saved the sheet during the run, with KiSim's drawings on it."""
        saved = _modified_time(self._file)
        if saved == self._saved_at:
            return False
        if any(component.kind.adjustable for component in self._components.values()):
            with contextlib.suppress(OSError):
                text = self._file.read_text(errors="replace")
                if symbols.CONTROL_PREFIX not in text and not re.search(r"\(sheet\s", text):
                    self._saved_at = saved  # another program changed the file: leave it be
                    return False
        return True

    def _clean_saved_file(self) -> None:
        """The user saved during the run, so the file holds live values. Save it again without.

        If they have edited the schematic since, saving would be their decision, so wait for
        their next save. That one, or stopping, cleans the file.
        """
        if self._schematic.is_document_modified():
            return
        # All of it, however busy KiCad is. Should it not answer at all, _tick() starts the view
        self._undrawn = True
        self._patiently(self._view.stop)
        self._patiently(self._keep_programs)
        self._patiently(self._schematic.save)
        self._saved_at = _modified_time(self._file)
        self._patiently(lambda: self._view.start(self._parts))
        self._undrawn = False

    def _write_state(self, running: bool) -> None:
        if running and self._state_written and state.should_stop(self.state_path, self._session):
            return  # leave the request to stop, which the main loop is about to see
        try:
            # Keep a pause that the Pause button set since the last write
            paused = running and self._state_written and state.is_paused(self.state_path)
            state.write(self.state_path, self._session, running, self._parts, paused)
            self._state_written = True
        except OSError:
            pass  # a read-only project can still be simulated

    def _asked_to_stop(self) -> bool:
        # A file that could not be written is an earlier run's, and says nothing of this one
        return self._state_written and state.should_stop(self.state_path, self._session)

    def _is_replaced(self) -> bool:
        data = state.read(self.state_path)
        return self._state_written and data is not None and data.get("session") != self._session

    def _patiently(self, action, tries: int = 0) -> None:
        """Run an action, waiting while KiCad is busy. With `tries`, give up quietly instead."""
        attempt, silent_since = 0, None
        while True:
            attempt += 1
            try:
                result = action()
                self._busy_since = None
                return result
            except ApiError as error:
                if not link.is_busy(error):
                    raise
                self._busy_since = self._busy_since or time.monotonic()
                silent_since = None
                if tries and attempt >= tries:
                    return
            except ConnectionError:
                silent_since = silent_since or time.monotonic()
                if time.monotonic() - silent_since > GIVE_UP_AFTER:
                    raise
            time.sleep(TICK)


@dataclasses.dataclass
class _Press:
    """A push button being pressed: see App._follow_presses()."""

    down: bool = False
    until: float = 0.0  # when it is to come up, or may go down again
    waiting: int = 0  # presses still to come


def _with_fields(parts, additions: dict[str, dict[str, str]]):
    return [
        dataclasses.replace(part, fields={**part.fields, **additions[part.uuid]})
        if part.uuid in additions
        else part
        for part in parts
    ]


def _modified_time(path: Path) -> int:
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return 0
