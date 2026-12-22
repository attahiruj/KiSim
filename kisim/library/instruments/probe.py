"""A voltage probe. It takes no part in the circuit and only shows a voltage beside itself.

With one pin, such as a test point, it measures that net against ground. With pins named + and
-, such as KiCad's differential voltmeter, it measures between them; other pins are ignored.
An oscilloscope with no inputs wired shows each probe as one of its channels.
"""

from __future__ import annotations

from kisim.circuit.errors import ModelError
from kisim.library.kind import Kind, net

TEST_POINTS = ("", "_Alt", "_Flag", "_Probe", "_Small", "_Square")


class Probe(Kind):
    role = "probe"
    pins = (("+",), ("-",))
    stock = frozenset(
        {f"Connector:TestPoint{variant}" for variant in TEST_POINTS}
        | {"Simulation_SPICE:VOLTMETER_DIFF"}
    )
    in_circuit = False
    measures_current = False
    default_probe = "v"
    traceable = True

    def stock_fields(self, value, sim_params, symbol=""):
        return {"KiSim.Role": self.role, "KiSim.Probe": "v"}

    def nets(self, part):
        if any(pin.name == "-" for pin in part.pins):
            return net(part, ("+",)), net(part, ("-",))
        if len(part.pins) == 1:
            return net(part, (part.pins[0].number,)), ""  # against ground
        raise ModelError("a probe needs one pin, or pins named + and -")

    def results(self, currents, voltages, params):
        return {"v": voltages[0] - voltages[1]}


KIND = Probe()
