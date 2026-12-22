# Development

## Install details

- The package installs the plugin and KiSim's symbol library together. KiCad adds the library
  as `PCM_KiSim`, and uninstalling the package removes both. If the manager's "Automatically
  add installed libraries" option is off, KiSim adds the library itself on its first Start, as
  `KiSim`.
- Linked from this folder, KiSim adds its library as `KiSim` on its first Start. If
  `KiSim:Oscilloscope` is not in the symbol chooser yet, restart KiCad once. If you move the
  folder, KiSim points the library at the new place on its next run. A `KiSim` library you
  added yourself is left alone. Installing the package later replaces the `KiSim` row with
  `PCM_KiSim`.
- `kisim install`, from PyPI, copies the plugin to `kisim` in KiCad's plugin folder, where it
  behaves as a linked folder does. It leaves a linked folder alone, and refuses while the package
  is installed, as KiCad would then show KiSim twice.
- `tools/package.py` writes the package to `dist/` and checks it with kicad-python's package
  validator.

## Tests

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```

Tests that need KiCad run it headless through `kicad-cli`, and are skipped without KiCad 11.
Headless KiCad takes no clicks, so try anything about clicking or selecting in KiCad itself too.
Tests of KiSim's own windows open them for a moment, and are skipped without a display. The code
is formatted with `ruff format`.

## Releasing

1. Run the tests on a machine with KiCad 11. GitHub has no KiCad, so it skips those that need it.
2. Raise `__version__` in `kisim/__init__.py`, commit and push.
3. Tag that commit and push the tag:

   ```sh
   git tag v0.3.6 && git push origin v0.3.6
   ```

`.github/workflows/release.yml` then checks that the tag matches `__version__`, runs the tests,
publishes to PyPI, and makes a GitHub release with the PyPI files and the Plugin and Content
Manager zip. A version can be uploaded to PyPI only once, so a mistake needs a new version.

PyPI trusts the workflow itself, so there is no token to store. That is set up once, at
<https://pypi.org/manage/account/publishing/>: project `kisim`, owner `attahiruj`, repository
`KiSim`, workflow `release.yml`, environment `pypi`.

`tools/package.py` prints the zip's SHA-256 and sizes, which a PCM repository lists alongside its
download URL.

## Layout

```
plugin.json            KiCad's manifest: actions, icons, runtime
requirements.txt       what KiCad installs into the plugin's environment
actions/               the scripts KiCad runs; each only calls kisim.actions
resources/icons/       toolbar icons
resources/symbols/     KiSim's symbol library, with the oscilloscope
pyproject.toml         the PyPI package, and settings for the development tools
.github/workflows/     tests on each push, and releases on each version tag
tools/package.py       builds the package for KiCad's Plugin and Content Manager
tools/make_examples.py builds the example schematics through a headless KiCad
kisim/
  actions.py           what each toolbar action does
  cli.py               the PyPI package's `kisim install` command
  circuit/             schematic data, units, errors, and the circuit model
  library/             one module per kind of part, by category
    kind.py            the interface every kind implements
    sketch.py          the shapes kinds draw themselves with
    ratings.py         rated volts and amps, shared by lamps and buzzers
    sources/  passives/  semiconductors/  indicators/  inputs/  instruments/
  engine/              solvers: DC steady states, and real-time transients (ngspice)
  scope/               the oscilloscope's recording, trigger, measurements and settings
  kicad/               reading the schematic and drawing on it, and adding KiSim's library
  ui/
    panel.py           the floating window, with its settings
    scope.py           the oscilloscope's window
    entry.py           the box for typing a part's value
    taps.py            counting quick clicks, by reading the mouse
  session/
    app.py             a running simulation: clicks in, values out
    run_settings.py    speed, step and start paused, kept between runs
    state.py           the state file, which Pause, Stop and the toolbar button go through
tests/                 mirrors kisim/; shared helpers in tests/support
docs/                  these pages
examples/              the example projects
```

## Adding a part

Everything about one kind of part lives in one module under `kisim/library`. To add one, such
as a light sensor:

1. Create `kisim/library/sensors/` with an `__init__.py` saying what belongs there, if it does
   not exist yet.
2. In `sensors/light.py`, subclass `Kind` from `kisim/library/kind.py`. Set its `role`, `pins`
   and the stock KiCad symbols it adopts, and override what it needs: `params()` to read its
   fields, `spice()` for the netlist, `results()` for what it reports, the input methods if
   clicks change it, `adjust()`, `setting()` and `typed()` with `adjustable = True` if it gets
   − and + buttons and a value to type (as a source does), `settle()` if it changes by itself
   after a solve (as a fuse blows), `timed` and `period()` if it only makes sense over time (as a
   sine source does), and `draw()` if it draws itself during a run. End with `KIND = Light()`, or
   `KINDS = (...)` for closely related kinds in one module.

   A part may have any number of pins: `pins` lists them in the order `spice()` and `results()`
   take them. Only parts that are clicked or that change look need a drawing; the others keep
   KiCad's own. A drawing runs between the two pins named by `frame`; for a part whose pins are
   not on one line, `side` names a pin its drawing faces.
3. List the module in `_MODULES` in `kisim/library/__init__.py`.
4. Add tests under `tests/library/sensors/`. `tests/library/test_kinds.py` already checks
   every kind against the interface, and `tests/library/test_stock_symbols.py` checks its stock
   symbols and their pins against KiCad's installed libraries.

No other file changes. A test fails if code outside the library names a role.

## Examples

`tools/make_examples.py` builds `ac_dc_blinker`, `scope_bench` and `dc_parts` through a headless
KiCad from a description of each: where its parts sit, the wires between them, and the notes
printed on the sheet, and its revision and date for the title block. `led_button` is drawn by
hand. The script checks that the wires make the nets intended and that they make a
circuit. Rebuilding an example overwrites its sheet, so close it in KiCad first. The sheets keep
a copy of each symbol they use, so they open without KiSim's library; their oscilloscopes name it
`PCM_KiSim`, as the installed package calls it.

`tests/session/test_examples.py` reads each sheet as Start does, simulates it, and checks what its
notes promise:

- `ac_dc_blinker`: the rectified rail charges, the zener regulates it and the LEDs blink in
  turn; the scope's differential probe sees 12 V at 50 Hz; switching off lets the rail fall.
  The empty capacitor's surge at switch-on can blow the fuse by chance, as the notes warn, so
  the test replaces it as a user would.
- `led_button`: the LED lights while the button is pressed, and dims with a larger resistor.
- `scope_bench`: the four inputs show the pulse, the RC filter's rounded edges, the inductor's
  kickback and the sine.
- `dc_parts`: each switch, button, potentiometer and the fuse does what the notes say.

The tests find parts by what they are and what they connect to, such as the red LED or the
button that feeds the buzzer, rather than by reference, so re-annotating a sheet does not break
them. The notes do name references, so a test checks that every part they name is on the sheet,
and that the sheet has a title, date and revision. When you change an example, update its notes,
raise its revision and date, and do the same in `tools/make_examples.py`.
