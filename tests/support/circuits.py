"""A hand-written LED and push button circuit, as kicad.link would read it."""

from dataclasses import replace

from kisim.circuit.schematic import Part, Pin


def part(reference, value, fields, *pins):
    return Part(
        uuid=f"uuid-{reference}",
        reference=reference,
        value=value,
        fields={f"KiSim.{name}": text for name, text in fields.items()},
        pins=[Pin(number, name, net) for number, name, net in pins],
    )


def circuit_parts(r1="330"):
    return {
        "V1": part(
            "V1",
            "5 V",
            {"Role": "vsource", "V": "5", "Version": "1"},
            ("1", "", "VIN"),
            ("2", "", "GND"),
        ),
        "R1": part("R1", r1, {"Role": "resistor"}, ("1", "", "VIN"), ("2", "", "A")),
        "D1": part(
            "D1",
            "LED",
            {"Role": "led", "Vf": "2.0", "Color": "red"},
            ("1", "K", "B"),
            ("2", "A", "A"),
        ),
        "SW1": part(
            "SW1",
            "SW_Push",
            {"Role": "button", "Mode": "toggle"},
            ("1", "1", "B"),
            ("2", "2", "GND"),
        ),
        "#PWR01": part("#PWR01", "GND", {}, ("1", "", "GND")),
    }


def without_field(p, name):
    return replace(p, fields={k: v for k, v in p.fields.items() if k != f"KiSim.{name}"})
