"""Microcontrollers running the user's own program.

- firmware: reads program files (Intel HEX, ELF, raw binary) into an Image.
- program: what the user's side and the running chip share: the program, its file, the serial
  port's bytes, and what state it is in.
- cpu: what a simulated processor offers, whatever its make. avr is one, on simavr.
- model: the Model (see kisim.logic.model) that puts any Cpu into a circuit.

Which parts there are, and their pins, is in kisim.library.mcus.
"""
