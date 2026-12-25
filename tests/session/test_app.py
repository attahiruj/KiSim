"""Starting a run and probing, through a headless KiCad 11."""

import itertools

import pytest
from kipy.errors import ApiError, ConnectionError
from kipy.proto.common import ApiStatusCode
from support.kicad import FIXTURE, needs_kicad, open_kicad

from kisim.kicad import link
from kisim.session.app import App

pytestmark = needs_kicad


def _strip_kisim_fields(text: str, reference: str) -> str:
    """The schematic text with the KiSim.* properties of one placed symbol removed."""
    start = text.index(f'(property "Reference" "{reference}"')
    start = text.rindex("\n\t(symbol", 0, start)
    out = text[:start]
    end = _close(text, text.index("(symbol", start))
    block = text[start:end]
    j = 0
    kept = ""
    while True:
        k = block.find('(property "KiSim.', j)
        if k < 0:
            break
        kept += block[j:k]
        j = _close(block, k)
    kept += block[j:]
    return out + kept + text[end:]


def _close(text: str, open_at: int) -> int:
    depth = 0
    for i in range(open_at, len(text)):
        if text[i] == "(":
            depth += 1
        elif text[i] == ")":
            depth -= 1
            if depth == 0:
                return i + 1
    raise ValueError("unbalanced")


def test_start_gives_a_stock_led_its_fields(tmp_path):
    path = tmp_path / FIXTURE.name
    path.write_text(_strip_kisim_fields(FIXTURE.read_text(), "D1"))
    with open_kicad(path) as kicad:
        schematic = kicad.get_schematic()
        d1 = next(p for p in link.read(schematic).parts if p.reference == "D1")
        assert "KiSim.Role" not in d1.fields

        App(schematic)  # builds the circuit; would raise if D1 were still bare
        d1 = next(p for p in link.read(schematic).parts if p.reference == "D1")
        assert d1.fields["KiSim.Role"] == "led" and d1.fields["KiSim.Color"] == "red"
        assert schematic.is_document_modified()  # one ordinary, undoable change
        symbol = next(s for s in schematic.get_symbols() if s.reference == "D1")
        assert not any(f.visible for f in symbol.proto.user_fields if f.name.startswith("KiSim."))


def test_clicking_a_wire_or_part_probes_it(kicad):
    schematic = kicad.get_schematic()
    app = App(schematic)
    r1 = next(s for s in schematic.get_symbols() if s.reference == "R1")
    app._probed = r1.id.value
    assert app.probe_reading().startswith("R1: ") and app.probe_reading().endswith("A")

    nets = link.read(schematic).nets
    wire = next(line for line in schematic.get_lines() if nets.get(line.id.value) == "GND")
    app._probed = wire.id.value
    assert app.probe_reading() == "GND: 0 V"


def test_restart_releases_clicked_parts_and_resumes(kicad):
    from kisim.session import state

    schematic = kicad.get_schematic()
    app = App(schematic)
    sw1 = next(s for s in schematic.get_symbols() if s.reference == "SW1").id.value
    d1 = next(s for s in schematic.get_symbols() if s.reference == "D1").id.value
    app._view.start(app._parts)
    try:
        app._inputs[sw1] = app._components[sw1].kind.click(app._inputs[sw1])
        app._engine.set_input(sw1, app._inputs[sw1])
        app._solve()
        app._write_state(running=True)
        assert app._parts[d1]["glow"] > 0.5
        state.toggle_pause(app.state_path)

        app.restart()
        assert app._inputs[sw1] is False and app._parts[sw1]["input"] is False
        assert app._parts[d1]["glow"] < 0.01
        assert not state.is_paused(app.state_path)
    finally:
        app._view.stop()
        app._write_state(running=False)


def _select(monkeypatch, name) -> None:
    """Have KiCad report as selected what `name` gives when called: a part's UUID, or a field."""

    def selection(schematic):
        wanted = name(schematic)
        parts = [s for s in schematic.get_symbols() if s.id.value == wanted]
        return parts[0] if parts else wanted

    monkeypatch.setattr(link, "selection", selection)
    monkeypatch.setattr(link, "name_of", lambda i: i.id.value if hasattr(i, "id") else i)


def _latching(monkeypatch) -> None:
    """Have the sheet's push button, SW1, stay down until clicked again, as a switch does."""
    from kisim.library.inputs.button import Button

    monkeypatch.setattr(Button, "springs_back", lambda self, params: False)


class _NoTaps:
    sees = True  # the mouse, that is
    held = False
    """No taps beyond the clicks KiCad reports, whatever the real mouse does meanwhile."""

    over = False
    taps = 0

    def take(self):
        count, self.taps = self.taps, 0
        return count

    def close(self):
        pass


def test_rapid_taps_each_step_the_value_without_reaching_kicad(kicad, monkeypatch):
    from kisim.kicad import symbols

    schematic = kicad.get_schematic()
    monkeypatch.setattr(schematic, "clear_selection", lambda: None)  # not in headless mode
    monkeypatch.setattr("kisim.session.app.Taps", _NoTaps)
    app = App(schematic)
    v1 = next(s for s in schematic.get_symbols() if s.reference == "V1").id.value
    start, step = app._inputs[v1], app._components[v1].params["quantity"].step
    app._view.start(app._parts)
    calls = []
    for name in ("shield", "unshield"):
        real = getattr(app._view, name)
        monkeypatch.setattr(
            app._view, name, lambda u, name=name, real=real: (calls.append(name), real(u))
        )
    selected = [symbols.control_name(v1, "plus")]
    _select(monkeypatch, lambda _s: selected.pop() if selected else None)
    try:
        app._tick()  # the click KiCad reports
        assert calls == ["shield"]
        assert app._inputs[v1] == pytest.approx(start + step)
        app._taps.taps = 3  # and three more, faster than KiCad would tell them apart
        app._tick()
        assert app._inputs[v1] == pytest.approx(start + 4 * step)
        app._taps.taps, app._taps.over = 1, True  # the last one just before they end
        app._tick()
        assert app._inputs[v1] == pytest.approx(start + 5 * step)
        assert calls == ["shield", "unshield"] and app._taps is None
    finally:
        app._view.stop()
        app._write_state(running=False)


def test_kicad_keeps_what_kisim_does_nothing_with(kicad, monkeypatch):
    """A setting or a plain part stays selected and unlocked, so a double click opens KiCad's
    editor. Values that change by themselves are still followed."""
    from kisim.kicad import symbols

    schematic = kicad.get_schematic()
    cleared = []
    monkeypatch.setattr(schematic, "clear_selection", lambda: cleared.append(1))
    monkeypatch.setattr("kisim.session.app.Taps", _NoTaps)
    app = App(schematic)
    ids = {s.reference: s.id.value for s in schematic.get_symbols()}
    app._view.start(app._parts)
    try:
        for clicked, name in (
            (symbols.control_name(ids["V1"], "setting"), "V1"),
            (symbols.control_name(ids["V1"], "unit"), "V1"),
            (ids["R1"], "R1"),
        ):
            _select(monkeypatch, lambda _s, clicked=clicked: clicked)
            app._tick()
            assert app.probe_reading().startswith(f"{name}: ")
            assert app._taps is None and not app._view._locked and not cleared
            app._busy_since = 1.0  # KiCad's editor is open
            said = "V1: type its voltage,\n0 to 20 V" if name == "V1" else "KiCad has a window open"
            assert app._message(False).startswith(said)
            app._busy_since = None
    finally:
        app._view.stop()
        app._write_state(running=False)


def test_a_sources_buttons_step_its_voltage_and_clicking_its_body_does_not(kicad, monkeypatch):
    from kisim.kicad import symbols

    schematic = kicad.get_schematic()
    monkeypatch.setattr(schematic, "clear_selection", lambda: None)  # not in headless mode
    monkeypatch.setattr("kisim.session.app.Taps", _NoTaps)
    app = App(schematic)
    monkeypatch.setattr(_NoTaps, "sees", False)  # so every click comes from KiCad
    v1 = next(s for s in schematic.get_symbols() if s.reference == "V1").id.value
    start = app._inputs[v1]
    app._view.start(app._parts)
    try:
        for clicked in (symbols.control_name(v1, "plus"), symbols.control_name(v1, "plus"), v1):
            _select(monkeypatch, lambda _schematic, name=clicked: name)
            app._tick()
        step = app._components[v1].params["quantity"].step
        assert app._inputs[v1] == pytest.approx(start + 2 * step)
        assert app._parts[v1]["v"] == pytest.approx(start + 2 * step)
        assert app.probe_reading().startswith("V1: ")  # its buttons probe it too

        _select(monkeypatch, lambda _s: symbols.control_name(v1, "minus"))
        app._tick()
        assert app._inputs[v1] == pytest.approx(start + step)

        app.restart()
        assert app._inputs[v1] == start
    finally:
        app._view.stop()
        app._write_state(running=False)


def test_quick_clicks_on_parts_count_and_never_reach_kicad(kicad, monkeypatch):
    _latching(monkeypatch)
    import time

    schematic = kicad.get_schematic()
    cleared = []
    monkeypatch.setattr(schematic, "clear_selection", lambda: cleared.append(1))
    monkeypatch.setattr("kisim.session.app.Taps", _NoTaps)
    app = App(schematic)
    ids = {s.reference: s.id.value for s in schematic.get_symbols()}
    sw1, r1 = ids["SW1"], ids["R1"]
    app._saved_at = app._file.stat().st_mtime_ns  # as run() does: no save to clean up after
    app._view.start(app._parts)
    clicked = [None]
    _select(monkeypatch, lambda _s: clicked[0])

    def tick(uuid=None):
        clicked[0] = uuid
        app._tick()

    try:
        tick(sw1)
        assert app._inputs[sw1] is True and app._view._locked == {sw1}
        app._taps.taps = 1  # a double click: pressed and released again
        tick()
        assert app._inputs[sw1] is False
        app._taps.taps = 3
        tick()
        assert app._inputs[sw1] is True

        tick(r1)  # another part at once: it is read, and left to KiCad
        assert app._view._locked == {sw1}
        assert app.probe_reading().startswith("R1: ")
        app._taps.over = True  # as the pointer has left SW1
        tick()
        assert app._view._locked == set() and app._taps is None

        # A right click selects for KiCad's menu: leave that alone, for as long as it lasts
        cleared.clear()
        app._right_until = time.monotonic() + 60
        tick(sw1)
        app._right_until = 0.0
        tick(sw1)
        assert app._inputs[sw1] is True and not cleared and app._taps is None
        tick()
        tick(sw1)  # an ordinary click after it
        assert app._inputs[sw1] is False and cleared
    finally:
        app._view.stop()
        app._write_state(running=False)


def test_a_part_can_be_clicked_again_after_its_menu_was_closed(kicad, monkeypatch):
    """KiCad keeps a right-clicked part selected once its menu closes."""
    _latching(monkeypatch)
    from kisim.session import app as app_module

    schematic = kicad.get_schematic()
    cleared = []
    monkeypatch.setattr(schematic, "clear_selection", lambda: cleared.append(1))
    monkeypatch.setattr("kisim.session.app.Taps", _NoTaps)
    now = [1000.0]
    monkeypatch.setattr(app_module.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(app_module.time, "sleep", lambda s: now.__setitem__(0, now[0] + s))

    class Mouse:
        at, left, right = (300, 300), False, False

        def read(self):
            return (*self.at, self.left)

    app = App(schematic)
    app._mouse = mouse = Mouse()
    sw1 = next(s for s in schematic.get_symbols() if s.reference == "SW1").id.value
    app._saved_at = app._file.stat().st_mtime_ns
    app._view.start(app._parts)
    selected = [None]
    _select(monkeypatch, lambda _s: selected[0])

    def passing(seconds):
        end = now[0] + seconds
        while now[0] < end:
            app._tick()
            app._wait()

    def right_click():
        mouse.right = True
        passing(0.1)
        mouse.right, selected[0] = False, sw1
        passing(1)

    def left_click(at):
        mouse.at, mouse.left = at, True
        passing(0.1)
        mouse.left = False
        passing(0.2)

    try:
        right_click()
        assert app._inputs[sw1] is False and not cleared  # left to the menu

        left_click((302, 301))  # Esc, then a click on the part, which stays selected
        monkeypatch.setattr(schematic, "clear_selection", lambda: selected.__setitem__(0, None))
        passing(0.5)
        assert app._inputs[sw1] is True

        app._taps = None
        right_click()
        left_click((400, 420))  # in the menu, or beside it to close it
        passing(0.5)
        assert app._inputs[sw1] is True and selected[0] is None
        selected[0] = sw1
        app._tick()  # so the next click counts at once
        assert app._inputs[sw1] is False
    finally:
        monkeypatch.undo()
        app._view.stop()
        app._write_state(running=False)


def test_what_is_clicked_while_paused_shows_at_once_and_acts_once_it_goes_on(kicad, monkeypatch):
    from kisim.kicad import symbols

    schematic = kicad.get_schematic()
    monkeypatch.setattr(schematic, "clear_selection", lambda: None)  # not in headless mode
    monkeypatch.setattr("kisim.session.app.Taps", _NoTaps)
    app = App(schematic)
    ids = {s.reference: s.id.value for s in schematic.get_symbols()}
    app._saved_at = app._file.stat().st_mtime_ns
    app._view.start(app._parts)
    app._write_state(running=True)
    clicks = [ids["SW1"], None, symbols.control_name(ids["V1"], "plus"), None]
    _select(monkeypatch, lambda _s: clicks.pop(0) if clicks else None)
    try:
        app._toggle_pause()
        for _ in range(4):
            app._tick()
        assert app._inputs[ids["SW1"]] is True and app._inputs[ids["V1"]] == 6
        assert app._view._shown[ids["SW1"]]["look"] is True
        assert app._view._shown[ids["V1"]]["setting"][0].setting == "6 V"
        assert app._parts[ids["D1"]]["glow"] < 0.01
        assert "press \u25b6" in app._message(paused=True)
        app._toggle_pause()
        app._tick()
        assert app._parts[ids["D1"]]["glow"] > 0.5
        assert app._parts[ids["V1"]]["v"] == pytest.approx(6)
    finally:
        app._view.stop()
        app._write_state(running=False)


def test_a_stop_asked_for_during_a_click_is_not_lost(kicad):
    from kisim.session import state

    app = App(kicad.get_schematic())
    app._write_state(running=True)
    assert state.request_stop(app.state_path)
    app._write_state(running=True)  # as a click in the same tick does
    assert state.should_stop(app.state_path, app._session)


def test_pause_works_where_no_state_can_be_written(kicad, monkeypatch):
    from kisim.session import state

    def refuse(*_args):
        raise OSError("read-only")

    app = App(kicad.get_schematic())
    monkeypatch.setattr(state, "_store", refuse)
    app._write_state(running=True)
    app._toggle_pause()
    assert app._paused
    app._toggle_pause()
    assert not app._paused


def test_a_circuit_that_stops_solving_keeps_the_run_and_can_recover(kicad, monkeypatch):
    from kisim.engine import EngineError

    app = App(kicad.get_schematic())
    good = app._engine.step

    def bad():
        raise EngineError("ngspice could not solve the circuit.")

    monkeypatch.setattr(app._engine, "step", bad)
    app._solve()
    assert "could not solve" in app._message(paused=False)
    monkeypatch.setattr(app._engine, "step", good)
    app._solve()
    assert app._message(paused=False) == ""


def test_it_says_so_while_kicad_has_a_window_open(kicad, monkeypatch):
    from kipy.errors import ApiError
    from kipy.proto.common import ApiStatusCode

    from kisim.session import app as module

    app = App(kicad.get_schematic())
    monkeypatch.setattr(module, "BUSY_AFTER", 0.0)

    def refused():
        raise ApiError("busy", code=ApiStatusCode.AS_BUSY)

    app._patiently(refused, tries=1)
    assert app._message(paused=False) == module.BUSY
    app._patiently(lambda: None, tries=1)
    assert app._message(paused=False) != module.BUSY


def test_a_push_button_comes_up_by_itself(kicad, monkeypatch):
    from types import SimpleNamespace

    from kisim.session import app as module

    schematic = kicad.get_schematic()
    monkeypatch.setattr(schematic, "clear_selection", lambda: None)
    monkeypatch.setattr(module, "Taps", _NoTaps)
    clock = [1000.0]
    app = App(schematic)
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    sw1 = next(s for s in schematic.get_symbols() if s.reference == "SW1").id.value
    app._saved_at = app._file.stat().st_mtime_ns
    app._view.start(app._parts)
    clicked = [sw1]
    _select(monkeypatch, lambda _s: clicked.pop() if clicked else None)

    def after(seconds):
        clock[0] += seconds
        app._tick()
        assert app._view._shown[sw1]["look"] is app._inputs[sw1]  # and it shows
        return app._inputs[sw1]

    try:
        assert after(0) is True
        assert after(module.PRESSED / 2) is True
        assert after(module.PRESSED) is False
        app._taps.over = True
        assert after(1) is False and not app._presses

        clicked.append(sw1)
        assert after(0) is True
        app._taps.taps = 2  # two more taps: it goes down for each
        downs, was = 1, True
        for _ in range(100):
            now = after(0.02)
            downs += now and not was
            was = now
        assert downs == 3 and was is False

        app._taps.taps, app._taps.held = 1, True  # held down on a further tap
        assert after(0) is True and after(5) is True
        app._taps.held = False
        assert after(0) is False
        app._taps.over = True
        after(1)

        app._toggle_pause()
        clicked.append(sw1)
        assert after(0) is True and after(5) is True  # until the circuit has seen it
        app._toggle_pause()
        assert after(0.1) is True and after(module.PRESSED) is False
    finally:
        app._view.stop()
        app._write_state(running=False)


@pytest.mark.parametrize(
    "name",
    [
        "02_lamp_dimmer_buzzer_fuse",
        "05_arduino_weather_station",
        "06_display_test",
    ],
)
def test_every_part_of_an_example_can_be_clicked(name, tmp_path, monkeypatch):
    """As the main loop would, and with every button too."""
    import shutil
    from pathlib import Path

    from support.kicad import open_kicad

    from kisim import native
    from kisim.kicad import symbols

    if name[3:].startswith(("arduino", "display")) and native.library() is None:
        pytest.skip("KiSim's compiled code is not built")
    source = Path(__file__).parents[2] / "examples" / name
    shutil.copytree(source, tmp_path / name, ignore=shutil.ignore_patterns("~*", "*.lck"))
    monkeypatch.setattr("kisim.session.app.Taps", _NoTaps)
    monkeypatch.setattr(_NoTaps, "over", True)
    with open_kicad(tmp_path / name / f"{name}.kicad_sch") as kicad:
        schematic = kicad.get_schematic()
        monkeypatch.setattr(schematic, "clear_selection", lambda: None)
        app = App(schematic)
        app._saved_at = app._file.stat().st_mtime_ns
        if app._circuit.timed:
            app._engine.start()
        app._view.start(app._parts)
        clicks = []
        for uuid, component in app._components.items():
            clicks.append(uuid)
            if component.kind.adjustable:
                rows = len(component.kind.rows(app._inputs[uuid], component.params))
                roles = itertools.product(("minus", "plus", "setting"), range(rows))
                clicks += [symbols.control_name(uuid, role, row) for role, row in roles]
        _select(monkeypatch, lambda _s: clicks.pop() if clicks else None)
        try:
            for _ in range(len(clicks) + 1):
                app._tick()
            assert not clicks and not app._failure
        finally:
            app._view.stop()
            if app._circuit.timed:
                app._engine.stop()
            app._write_state(running=False)


def test_each_quantity_of_a_sensor_is_stepped_and_typed_by_itself(monkeypatch):
    from pathlib import Path

    from support.kicad import open_kicad

    from kisim.kicad import symbols

    name = "05_arduino_weather_station"
    monkeypatch.setattr("kisim.session.app.Taps", _NoTaps)
    monkeypatch.setattr("kisim.session.app.LOOK_EVERY", 0.0)
    source = Path(__file__).parents[2] / "examples" / name / f"{name}.kicad_sch"
    with open_kicad(source) as kicad:
        schematic = kicad.get_schematic()
        monkeypatch.setattr(schematic, "clear_selection", lambda: None)
        app = App(schematic)
        app._write_state = lambda running: None  # the example itself stays as it is
        app._saved_at = app._file.stat().st_mtime_ns
        dht = next(u for u, c in app._components.items() if c.kind.role == "dht")
        app._view.start(app._parts)
        selected = [None]
        _select(monkeypatch, lambda _s: selected[0])

        def click(role, row):
            selected[0] = symbols.control_name(dht, role, row)
            app._tick()
            selected[0] = None
            app._tick()
            return app._inputs[dht][1]

        try:
            assert app._inputs[dht][1] == (25, 50)
            assert click("plus", 1) == (25, 51)
            assert click("minus", 0) == (24, 51)
            assert click("plus", 1) == (24, 52)
            app._view.unshield(dht)  # until then its buttons are only drawn
            [symbol] = app._view._fetch([dht])
            fields = {app._view._parse(f.name): f for f in symbol.proto.user_fields}
            assert fields[dht, "setting", 0].text.text == "24"
            fields[dht, "setting", 0].text.text = "7"
            fields[dht, "setting", 1].text.text = "80"
            schematic.update_items([symbol])
            app._tick()
            assert app._inputs[dht][1] == (7, 80)
        finally:
            app._view.stop()
            app._engine.stop()


def test_nothing_is_redrawn_in_the_middle_of_a_click(monkeypatch):
    from kisim.session import app as app_module

    now, down = [100.0], [False]
    app = App.__new__(App)
    app._taps, app._down_since, app._up_at = None, None, 0.0
    app._mouse = type("M", (), {"read": lambda self: (5, 5, down[0])})()
    monkeypatch.setattr(app_module.time, "monotonic", lambda: now[0])

    def at(time, pressed):
        now[0], down[0] = time, pressed
        return app._is_clicking()

    assert not at(100, False)
    assert at(101, True) and at(101.1, True)
    assert at(101.12, False)  # KiCad may only now be selecting
    assert not at(101.2, False)
    assert at(102, True) and not at(102.5, True)  # held: the display goes on
    app._taps = object()
    assert not at(103, True)  # KiSim counts these itself


def test_a_setting_typed_in_kicads_own_editor_counts_and_is_stepped_from(kicad, monkeypatch):
    from kisim.kicad import symbols

    schematic = kicad.get_schematic()
    monkeypatch.setattr(schematic, "clear_selection", lambda: None)
    monkeypatch.setattr("kisim.session.app.Taps", _NoTaps)
    monkeypatch.setattr("kisim.session.app.LOOK_EVERY", 0.0)
    app = App(schematic)
    app._saved_at = app._file.stat().st_mtime_ns
    v1 = next(s for s in schematic.get_symbols() if s.reference == "V1").id.value
    app._view.start(app._parts)
    selected = [None]
    _select(monkeypatch, lambda _s: selected[0])

    def field(role):
        [symbol] = app._view._fetch([v1])
        fields = symbol.proto.user_fields
        return symbol, next(f for f in fields if app._view._parse(f.name) == (v1, role, 0))

    def in_kicad(text, role="setting"):
        symbol, found = field(role)
        found.text.text = text
        schematic.update_items([symbol])

    try:
        in_kicad("12")
        app._tick()
        assert app._inputs[v1] == 12 and app._parts[v1]["v"] == pytest.approx(12)
        in_kicad("7")
        selected[0] = symbols.control_name(v1, "minus")  # clicked before KiSim has looked
        app._tick()
        selected[0] = None
        assert app._inputs[v1] == 6
        app._view.unshield(v1)  # until then its buttons are only drawn
        app._tick()
        for wrong, role in (("999", "setting"), ("kg", "unit"), ("999", "setting")):
            in_kicad(wrong, role)
            app._tick()
            app._tick()
            assert app._inputs[v1] == 6
            assert "V1: " in app._message(False)
            assert (field("setting")[1].text.text, field("unit")[1].text.text) == ("6", "V")
        assert "V1: It must be from 0 to 20 V" in app._message(False)
    finally:
        app._view.stop()
        app._write_state(running=False)
    assert not schematic.is_document_modified()


def test_slow_redraws_let_clicks_through_and_go_on_where_they_were(monkeypatch):
    import collections

    from kisim.session import app as app_module

    now, shown = [100.0], []

    def show(uuid, _values):
        shown.append(uuid)
        now[0] += 0.05  # as a display with much on it takes

    app = App.__new__(App)
    app._parts = {name: {} for name in "abcde"}
    app._to_show, app._redrawn_at = collections.deque(), 0.0
    app._view = type("V", (), {"show": staticmethod(show)})()
    app._circuit = type("C", (), {"timed": True})()
    clicking = [False]
    monkeypatch.setattr(app, "_is_clicking", lambda: clicking[0])
    monkeypatch.setattr(app_module.time, "monotonic", lambda: now[0])

    assert not app._redraw() and shown == ["a", "b"]
    clicking[0] = True
    assert not app._redraw() and shown == ["a", "b"]
    clicking[0] = False
    assert not app._redraw() and app._redraw()
    assert shown == list("abcde")
    assert not app._redraw() and shown[5:] == ["a", "b"]  # the next round is due already
    now[0] += 1
    assert not app._redraw() and app._redraw() and shown == list("abcde") * 2
    app._redrawn_at = now[0]
    assert not app._redraw() and len(shown) == 10  # and now it is not


def _busy_once(monkeypatch, target, name):
    """Have KiCad refuse the next call of `name`, as while one of its windows is open."""
    real, left = getattr(target, name), [1]

    def call(*args, **kwargs):
        if left[0]:
            left[0] = 0
            raise ApiError("busy", code=ApiStatusCode.AS_BUSY)
        return real(*args, **kwargs)

    monkeypatch.setattr(target, name, call)


@pytest.mark.parametrize("step", ["stop", "save", "start"])
def test_cleaning_a_saved_file_is_finished_however_busy_kicad_is(kicad, monkeypatch, step):
    schematic = kicad.get_schematic()
    app = App(schematic)
    _select(monkeypatch, lambda _s: None)
    before = {s.id.value: s.definition.proto for s in schematic.get_symbols()}
    app._saved_at = 0
    app._view.start(app._parts)
    schematic.save()
    assert "KiSim.Control" in app._file.read_text()
    _busy_once(monkeypatch, schematic if step == "save" else app._view, step)
    app._patiently(app._tick, tries=1)
    assert "KiSim.Control" not in app._file.read_text()
    app._view.stop()
    assert {s.id.value: s.definition.proto for s in schematic.get_symbols()} == before


def test_a_file_another_program_changed_is_left_alone(kicad, monkeypatch):
    app = App(kicad.get_schematic())
    _select(monkeypatch, lambda _s: None)
    app._saved_at = 0
    app._view.start(app._parts)
    text = app._file.read_text() + "\n"
    app._file.write_text(text)
    try:
        app._tick()
    finally:
        app._view.stop()
    app._finish()
    assert app._file.read_text() == text


def test_nothing_is_drawn_on_the_sheet_itself(kicad):
    schematic = kicad.get_schematic()
    app = App(schematic)
    app._view.start(app._parts)
    app._view.stop()
    before = [s.proto for s in schematic.get_symbols()]
    for uuid, values in app._parts.items():
        app._view.show(uuid, {**values, "input": True, "glow": 1.0})
        app._view.lock(uuid)
        app._view.shield(uuid)
    assert [s.proto for s in schematic.get_symbols()] == before


def test_a_run_does_not_take_over_the_pause_of_one_that_was_killed(kicad):
    from kisim.session import state

    app = App(kicad.get_schematic())
    state.write(app.state_path, "an earlier run", True, {}, paused=True)
    assert not app._paused and not app._asked_to_stop() and not app._is_replaced()
    app._write_state(running=True)
    assert not app._paused
    app._write_state(running=False)


def test_the_drawings_come_back_after_kicad_was_silent_at_the_wrong_moment(kicad, monkeypatch):
    app = App(kicad.get_schematic())
    _select(monkeypatch, lambda _s: None)
    app._saved_at = 0
    app._view.start(app._parts)
    kicad.get_schematic().save()

    def silent(_values):
        raise ConnectionError("no answer")

    with monkeypatch.context() as patch:
        patch.setattr("kisim.session.app.GIVE_UP_AFTER", 0)
        patch.setattr(app._view, "start", silent)
        with pytest.raises(ConnectionError):
            app._tick()
    assert app._view._commit is None
    app._tick()
    assert app._view._commit is not None
    app._view.stop()
