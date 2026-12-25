"""What every make of microcontroller shares: it is a Chip that runs the user's program.

A make is a subclass of Mcu, in a module beside this one, which gives cpu() and check(). Each of
its parts is a Variant with:

    pins        the signal pins, each as its names on the symbol; the first is the datasheet's
    maybe       more of them, that only some packages have
    hertz       the clock, unless the schematic's KiSim.Clock says otherwise
    supply      for a board: its own supply volts, or None
    feeds       for a board: pins with other fixed voltages, as ((names, volts), ...)

The program's file is the KiSim.Firmware field, set in KiCad's Properties or by KiSim's window for the
part.
"""

from __future__ import annotations

from pathlib import Path

from kisim.circuit.errors import ModelError
from kisim.circuit.units import parse_value
from kisim.library.chip import Chip
from kisim.library.variant import Family, Variant
from kisim.mcu.cpu import Cpu
from kisim.mcu.firmware import FirmwareError, Image
from kisim.mcu.model import McuModel
from kisim.mcu.program import Program
from kisim.mcu.sketch import Build

CLOCK_FIELD = "KiSim.Clock"
FIRMWARE_FIELD = "KiSim.Firmware"


class Mcu(Chip, Family):
    programmable = True
    pull_up = 35e3  # ohms
    fastest = 50e6  # Hz, of any clock that makes sense

    def cpu(self, variant: Variant, hertz: float) -> Cpu:
        """A new processor for this part. Raises CpuError if this computer cannot run it."""
        raise NotImplementedError(self.role)

    def check(self, variant: Variant, image: Image) -> None:
        """Raise FirmwareError if a program is not for this part."""
        raise NotImplementedError(self.role)

    def compiler(self, variant: Variant, hertz: float, path: Path) -> Build:
        """Start to compile an Arduino sketch for this part. Raises FirmwareError if that cannot
        be."""
        raise FirmwareError("KiSim cannot compile sketches for this chip: load a .hex file")

    # --- What Mcu does with those

    def stock_fields(self, value, sim_params, symbol=""):
        fields = super().stock_fields(value, sim_params, symbol)
        # Empty, so that Properties has it to fill in
        return fields and {**fields, FIRMWARE_FIELD: ""}

    @property
    def pins(self):
        return self.pins_for()

    def pins_for(self, name=""):
        variant = self.by_symbol(name) or self.by_name(name) or self.variants[0]
        feeds = tuple(names for names, _ in variant["feeds"])
        return (self.supply_pin, self.ground_pin, *variant["pins"], *feeds)

    def signals_of(self, part):
        variant = self.variant(part)
        there = {pin.name for pin in part.pins}
        return (*variant["pins"], *(n for n in variant["maybe"] if there.intersection(n)))

    def feeds_of(self, part):
        return self.variant(part)["feeds"]

    def needs_supply(self, part):
        return self.variant(part)["supply"] is None

    def own_supply(self, params):
        return params["variant"]["supply"]

    def params(self, part):
        variant = self.variant(part)
        hertz = self._clock(part, variant)
        return {
            **self.wired(part),
            "variant": variant,
            "hertz": hertz,
            "pull_up": self.pull_up,
            "cpu": lambda: self.cpu(variant, hertz),
            "program": Program(
                lambda image: self.check(variant, image),
                lambda path: self.compiler(variant, hertz, path),
            ),
            "firmware": part.fields.get(FIRMWARE_FIELD, "").strip(),
            "about": variant.name,
        }

    def _clock(self, part, variant) -> float:
        text = part.fields.get(CLOCK_FIELD, "").strip()
        if not text:
            return variant["hertz"]
        try:
            hertz = parse_value(text, "Hz")
        except ValueError:
            hertz = 0.0
        if not 1000 <= hertz <= self.fastest:
            raise ModelError(f"{CLOCK_FIELD} must be a frequency such as 16MHz, not '{text}'")
        return hertz

    def model(self, params):
        return McuModel(params)
