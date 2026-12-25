"""Models by themselves: time, pins, power and digital nets."""

import pytest

from kisim.logic.model import Model, Pin
from kisim.logic.scheduler import LogicError, Scheduler
from kisim.logic.system import DigitalNet, System


def test_events_run_in_time_order_and_can_be_cancelled():
    scheduler, seen = Scheduler(), []
    scheduler.at(2, lambda: seen.append("b"))
    scheduler.at(1, lambda: seen.append("a"))
    scheduler.at(2, lambda: seen.append("c"))
    scheduler.at(1.5, lambda: seen.append("never")).cancel()
    scheduler.at(9, lambda: seen.append("late"))
    scheduler.run(5)
    assert seen == ["a", "b", "c"]
    assert scheduler.now == 5


def test_a_pin_reads_with_hysteresis():
    pin, seen = Pin("IN"), []
    pin.watch(seen.append)
    for volts in (2.5, 3.6, 2.5, 1.4, 2.5):
        pin.sense(volts, 5.0)
    assert seen == [True, False]


def test_a_pin_falls_back_to_its_pull_when_released():
    pin = Pin("IO", ohms=25)
    pin.pull(up=10e3)
    assert (pin.up, pin.down) == (1e-4, 0)
    pin.drive(False)
    assert (pin.up, pin.down) == (0, 0.04)
    pin.release()
    assert (pin.up, pin.down) == (1e-4, 0)


class Inverter(Model):
    def start(self):
        self.pin("OUT").drive(True)
        self.pin("IN").watch(lambda high: self.pin("OUT").drive(not high))


def _inverter(system, name):
    pins = {"IN": Pin("IN"), "OUT": Pin("OUT")}
    return system.add_chip(name, lambda: Inverter({}), pins, 2.0)


def test_chips_drive_each_other_over_a_digital_net():
    system = System()
    a, b = _inverter(system, "U1"), _inverter(system, "U2")
    middle = DigitalNet("M", pins=[(a, a.pins["OUT"]), (b, b.pins["IN"])])
    system.add_net(middle)
    a.power(5)
    b.power(5)
    system.scheduler.run(0)
    assert middle.volts == pytest.approx(5)
    assert b.pins["OUT"].down
    a.sense(a.pins["IN"], 5)
    system.scheduler.run(0)
    assert middle.volts == 0
    assert b.pins["OUT"].up


def test_chips_that_never_settle_are_an_error_rather_than_a_hang():
    system = System()
    a = _inverter(system, "U1")
    system.add_net(DigitalNet("L", pins=[(a, a.pins["OUT"]), (a, a.pins["IN"])]))
    a.power(5)
    with pytest.raises(LogicError, match="without end"):
        system.scheduler.run(1)


def test_losing_power_lets_go_of_pins_and_forgets_events():
    started = []

    class Clock(Model):
        def start(self):
            started.append(self.now)
            self.pin("OUT").drive(True)
            self.after(1, lambda: started.append("tick"))

    system, pin = System(), Pin("OUT")
    chip = system.add_chip("U1", lambda: Clock({}), {"OUT": pin}, 3.0)
    chip.power(2.0)
    assert not started
    chip.power(5.0)
    assert pin.up
    chip.power(1.0)
    assert not pin.up
    system.scheduler.run(2)
    chip.power(5.0)
    assert started == [0.0, 2.0]


def test_a_failing_model_names_its_part():
    class Broken(Model):
        def start(self):
            self.pin("MISSING")

    chip = System().add_chip("U7", lambda: Broken({}), {}, 0.0)
    with pytest.raises(LogicError, match="U7's model failed: KeyError"):
        chip.power(5)


def test_a_digital_net_follows_its_supply():
    system = System()
    a, b = _inverter(system, "U1"), _inverter(system, "U2")
    middle = DigitalNet("M", pins=[(a, a.pins["OUT"]), (b, b.pins["IN"])])
    system.add_net(middle)
    for volts in (5, 3.3):
        a.power(volts)
        b.power(volts)
        system.scheduler.run(0)
        assert middle.volts == pytest.approx(volts)
