# Oscilloscope

A circuit with an oscilloscope, or with a sine or pulse source, runs over time instead of as DC
steady states: ngspice simulates it continuously in the background, paced to real time, so
capacitors charge, inductors oppose change, and waveforms move. Clicks still work during the
run, and pause in KiSim's floating window freezes time.

To place a scope, use the Oscilloscope from KiSim's symbol library: `PCM_KiSim:Oscilloscope`
when installed from a package, or `KiSim:Oscilloscope` (see the README's Install). Then either:

- **Wire its inputs**, A to D, to the nets to watch. Each is measured against ground; unused
  inputs can stay unconnected. The scope shows only its wired inputs.
- **Or leave them all unwired, and place probes**: test points (`Connector:TestPoint` and its
  variants) or differential voltmeters (`Simulation_SPICE:VOLTMETER_DIFF`). The scope shows
  each probe as a channel named after it, such as TP1, in order of reference, up to 8. A test
  point is measured against ground, a differential voltmeter between its + and − pins. Probes
  past the eighth are left out, and KiSim says so.

On Start, each scope opens its own window. It is an ordinary window, with minimize, maximize and
close buttons. Closing it only hides it: click the scope's symbol to show it again. Its settings
are kept for next time, per schematic and scope. A new one opens in the lower right corner, and gives each channel a scale
its trace fits in, until you set that channel yourself. Every button explains itself when the pointer
rests on it, and **?** (or F1) lists every mouse gesture and key. It has:

- **Up to 8 channels**, one row each, with a summary of its settings. Click a row to select the
  channel (or press 1 to 8); its dot shows or hides it (or press H). The selected channel's V/div,
  position, coupling (DC, AC or GND) and invert are set below the list.
- **Horizontal**: time base from 100 ns to 1 s per division, and the offset from the trigger.
- **Trigger** on any channel, rising or falling, at a level; **50%** puts the level halfway up
  the signal. Auto mode runs free when nothing triggers, and rolls from 50 ms/div up. Normal
  waits for a trigger. Single captures one screen, at the first trigger
  after you press it, and stops. **Run / Stop** holds the screen.
  Position says where the trigger sits across the screen.
- **Autoset**: fits each shown channel into its own band of the screen and the time base to about
  three periods of the first repeating signal, triggers on it, and sets the offset back to 0.
- **Measurements** of each trace: Vpp, Vrms, mean, max, min, frequency and duty cycle. With
  many traces, the table scrolls.
- **Cursors**: two time cursors, with Δt and 1/Δt, and each trace's voltage at both and between
  them, as extra columns of the measurements. Drag a cursor's line to move it.
- **Math**: the Math menu adds the first channel plus, minus or times the second, such as A−B or
  TP1−TP2, on the first channel's scale.
- **XY mode**: the second channel against the first, such as for Lissajous figures.
- **Export CSV** of what the screen shows.
- **Typed values**: click a number between − and + to type another. Its unit stays beside it, and
  its limits show under the screen. Enter sets it, Esc puts it back. V/div and time/div take the
  nearest step. The wheel over a value steps it.
- **Scales on the screen**: times from the trigger along the bottom, the selected channel's volts
  up the right (in XY mode, each axis in its channel's volts), and every trace's V/div and the
  time/div in the top left. The top right shows the time and voltage under the pointer.
- **Markers to drag** on the screen's edges. The pointer changes over them, and the line under the
  screen says what a drag there does:

  | Marker | Drag it to |
  |---|---|
  | ▶ at the left edge, one per channel, at its 0 V | move that channel up or down; it also selects it |
  | ◀ at the right edge | set the trigger level; a dashed line shows the level while you drag, and for a moment after any change |
  | ▼ at the top | move the trigger across the screen |
  | A cursor's dashed line, numbered 1 or 2 | move that cursor |

- **Zoom and pan with the mouse** on the screen:

  | On the screen | Does |
  |---|---|
  | Wheel | time/div, keeping the time under the pointer in place |
  | Ctrl + wheel | the selected channel's V/div, keeping the voltage under the pointer in place |
  | Shift + wheel | pans through time, a division at a time |
  | Drag | pans: across through time, up and down the selected channel |
  | Double click | back to the trigger (offset 0) |

  In XY mode, the wheel zooms both channels' volts, and a drag moves the first channel across and
  the second up and down.

  The **Offset** control does the same panning by divisions; **0** goes back. Zoom and pan
  redraw at once from what is already recorded; the change is saved, and may restart the run
  with smaller steps, once you stop turning. A stopped screen keeps about ten screens of
  recording, so you can zoom into one capture and pan back through what led to it.
- **Keys**:

  | Key | Does |
  |---|---|
  | Space, S, A | run or stop, single shot, autoset |
  | C, X, M | cursors, XY, next math trace |
  | 1 to 8, H | select a channel, hide or show the selected one |
  | ← →, + − | pan a division, zoom time |
  | ↑ ↓, Page Up / Page Down | move the selected channel, zoom its volts |
  | 0 or Home | back to the trigger |
  | ? or F1, Esc | show or hide the list of controls, close it |

- **On top**: keeps it above KiCad. Click to let it go behind.

Below the controls, the window shows the simulated time and how fast it runs against real time.
A circuit that needs very small steps, such as a fast pulse, may run slower than real time; it
says so there. Making the time base much faster than the circuit's own step restarts the run
from time 0 with smaller steps.
