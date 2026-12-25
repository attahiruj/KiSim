# Contributing to KiSim

Bug reports, part models and fixes are all welcome.

## Report a problem

Open an issue with your KiCad version (**Help > About KiCad**), your system, what you did and what
happened. A small schematic that shows it helps most. If a run failed, add the message from the
warning icon at the bottom right of KiCad's window.

## Add a part

This is the easiest way in: most parts are one row of data or one short file, and need no KiCad to try.
[docs/models.md](docs/models.md) shows how, from a single row to a sensor on I2C, and
[docs/part_template.py](docs/part_template.py) is a file to copy.

A part is ready when:

- its figures are the datasheet's typical ones, and its docstring says what is left out
- it has a test that checks it against values printed in the datasheet
- it is in the tables of [docs/parts.md](docs/parts.md)

## Change the code

```sh
git clone https://github.com/attahiruj/KiSim.git
cd KiSim
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python native/build.py     # for microcontrollers; needs git and a C compiler
.venv/bin/python -m pytest
```

[docs/development.md](docs/development.md) describes the layout and the tests. Tests that need KiCad 11,
a display or the compiled code are skipped where those are missing, so say in your pull request which ran.

- Format with `ruff format`, and keep `ruff check --select F,E9,I` clean.
- Nothing outside `kisim/library` may know of a particular part. A test checks that.
- Write docstrings and docs in plain words, for someone who does not know the code.
- Make one change per pull request, with a test that fails without it.

## Licence

KiSim is GPL-3.0-or-later. By contributing you agree that your work is under it too. Do not copy code or
text from datasheets, libraries or other simulators unless their licence allows it, and say where it is from.
