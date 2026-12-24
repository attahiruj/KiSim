"""Parts from the user's own files."""

import pytest

from kisim import cli, library
from kisim.library import user

SENSOR = '''"""A strain gauge."""
from kisim.library.sensor import Quantity, Resistive

class Gauge(Resistive):
    role = "gauge"
    stock = frozenset({"Mine:Gauge"})
    quantities = (Quantity("strain", "%", 0.0, -1.0, 1.0, 0.1),)
    def params(self, part):
        return self.sensed(part)
    def ohms(self, values, params):
        return 350 * (1 + 0.02 * values["strain"])

KIND = Gauge()
'''
ROW = '''"""More temperature sensors."""
from kisim.library.variant import Variant

VARIANTS = {"tempsensor": (Variant("TMP37", {"Mine:TMP37"}, zero=0.0, slope=0.02,
    sees=(5.0, 100.0), supply=(2.7, 5.5), headroom=0.1, amps=50e-6, ohms=1.0),)}
'''


@pytest.fixture(autouse=True)
def restore():
    yield
    library.use(library.BUILT_IN)


def test_a_new_part_and_a_new_row_are_added(tmp_path):
    (tmp_path / "gauge.py").write_text(SENSOR)
    (tmp_path / "temperatures.py").write_text(ROW)
    assert user.load(tmp_path) == []
    assert library.by_symbol("Mine:Gauge").role == "gauge"
    family = library.by_symbol("Mine:TMP37")
    assert family.by_name("TMP37")["slope"] == 0.02
    assert library.by_symbol("Sensor_Temperature:TMP36xS") is family
    assert user.load(tmp_path) == []  # again is no clash
    assert user.load(tmp_path / "missing") == []
    assert library.kind("gauge") is None


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("raise RuntimeError('oops')", "RuntimeError: oops"),
        ("import sys; sys.exit()", "SystemExit"),
        ("def (", "SyntaxError"),
        ("x = 1", "no KIND"),
        (SENSOR.replace('"gauge"', '"resistor"'), "already a part with this role"),
        (SENSOR.replace("Mine:Gauge", "Device:R"), "Device:R is already a resistor"),
        (SENSOR.replace("350 *", "nothing *"), "NameError"),
        (ROW.replace("slope=0.02,", ""), "KeyError"),
        (ROW.replace("TMP37", "TMP36"), "already a tmp36"),
        (ROW.replace("tempsensor", "resistor"), "no family 'resistor'"),
        (ROW.replace('{"Mine:TMP37"}, ', "").replace("slope=0.02,", ""), "TMP37: KeyError"),
    ],
)
def test_a_bad_file_is_named_and_left_out_and_the_others_still_work(tmp_path, text, message):
    (tmp_path / "bad.py").write_text(text)
    (tmp_path / "good.py").write_text(SENSOR.replace("gauge", "other").replace("Mine:G", "Mine:H"))
    (report,) = user.load(tmp_path)
    assert "bad.py" in report and message in report
    assert library.kind("other") is not None
    assert library.by_symbol("Device:R") is library.kind("resistor")
    assert library.kind("tempsensor").by_name("TMP37") is None


def test_check_model_command(tmp_path, capsys):
    path = tmp_path / "gauge.py"
    path.write_text(SENSOR)
    assert cli.main(["check-model", str(path)]) == 0
    assert "gauge" in capsys.readouterr().out
    path.write_text("x = 1")
    assert cli.main(["check-model", str(path)]) == 1
    assert "no KIND" in capsys.readouterr().err
    assert cli.main(["check-model", str(tmp_path / "none.py")]) == 1
