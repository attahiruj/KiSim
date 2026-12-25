"""NXP's PCF8574 and PCF8574A: eight more pins on I2C, as on the "I2C backpack" of character LCDs. A
pin is either held low, or high through a weak current source, which is also how it is an input. The
short strong pull on turning high is left out, so a load of many nanofarads rises slowly."""

from __future__ import annotations

from kisim.library.chip import Chip
from kisim.library.variant import Family, Variant
from kisim.logic.model import Model
from kisim.logic.protocols.i2c import I2cTarget

WEAK_OHMS = 50e3  # 100 uA at 5 V
STOCK = "Interface_Expansion"
PORT = tuple((f"P{i}",) for i in range(8))


class ExpanderModel(Model):
    def start(self):
        self.port = [self.pin(names[0]) for names in PORT]
        self.pin("INT").release()
        self.set(0xFF)
        self.known = 0xFF
        self.after(4e-6, self.settled)
        for pin in self.port:
            pin.watch(lambda _high: self.after(0, self.compare))
        I2cTarget(self, self.pin("SDA"), self.pin("SCL"), self.address, self)

    def address(self):
        return self.params["address"] | sum(self.pin(f"A{i}").high << i for i in range(3))

    def set(self, byte):
        self.latch = byte
        for i, pin in enumerate(self.port):
            if byte >> i & 1:
                pin.pull(up=WEAK_OHMS)
                pin.release()
            else:
                pin.pull()
                pin.drive(False)

    def read(self):
        levels = sum((pin.high or not pin.connected) << i for i, pin in enumerate(self.port))
        return levels & self.latch

    def compare(self):
        """An input that is not as it was when last read or written pulls INT low."""
        if (self.read() ^ self.known) & self.latch:
            self.pin("INT").drive(False)
        else:
            self.pin("INT").release()

    # --- What I2cTarget asks for

    def begin(self, reading):
        return True

    def receive(self, byte):
        self.set(byte)
        self.known = byte
        self.after(4e-6, self.settled)
        return True

    def settled(self):
        self.known = self.read()
        self.compare()

    def send(self):
        self.known = self.read()
        self.compare()
        return self.known

    def end(self):
        pass


class Expander(Chip, Family):
    role = "expander"
    signals = (("SDA",), ("SCL",), ("A0",), ("A1",), ("A2",), *PORT, ("INT", "~{INT}"))
    variants = (
        Variant("PCF8574", {f"{STOCK}:PCF8574{s}" for s in ("P", "T", "TS")}, address=0x20),
        Variant("PCF8574A", {f"{STOCK}:PCF8574{s}" for s in ("AP", "AT", "ATS")}, address=0x38),
    )

    def params(self, part):
        return {**self.wired(part), **self.variant(part).data}

    def least_supply(self, params):
        return 2.5

    def supply_amps(self, params):
        return 40e-6

    def model(self, params):
        return ExpanderModel(params)


KIND = Expander()
