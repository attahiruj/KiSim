"""The device's side of common buses, on a Model's pins.

- i2c: I2cTarget answers at an address.
- spi: SpiTarget answers while its select pin is low.
- onewire: OneWireTarget answers on a 1-Wire bus, by its serial number.
- registers: Registers, what most I2C and SPI chips look like from the bus. It plugs into either.

A model makes one of these in start(), and gives it an object to talk to: itself, or Registers.
So a chip's own module says only what its bytes mean. kisim.logic.bench has the other side, to try
a chip with.
"""
