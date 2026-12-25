"""KiSim: interactive circuit simulation inside the KiCad schematic editor.

Packages, from the bottom up. Each one only imports those above it in this list:

- circuit: what the schematic says, as plain data: its parts, values with units, and errors.
  circuit.model assembles a simulatable circuit using the library.
- library: one module per kind of part (resistor, LED, button, probe, sensor, microcontroller),
  grouped by category. Each says how its part simulates, reacts to clicks and looks.
  Nothing outside it names a specific kind.
- logic and mcu: what chips do over time, and processors running the user's programs, for the
  library's chips. native finds KiSim's compiled code for them.
- engine: solvers, such as ngspice, that turn a circuit into voltages and currents.
- kicad: reads the schematic from KiCad and draws on it during a run.
- ui: KiSim's floating window. Told what its buttons do, so it knows nothing else.
- session: a running simulation (its main loop) and its state file.
- actions: what each toolbar action does. The scripts in the top-level actions folder,
  which KiCad runs, only call these.
"""

__version__ = "0.3.6"
