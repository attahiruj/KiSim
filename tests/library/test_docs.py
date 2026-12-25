"""The examples in docs/models.md, and the file to copy beside it, work as they stand."""

import re
from pathlib import Path

import pytest

from kisim import library
from kisim.library import user
from kisim.logic.bench import Bench, I2cMaster

DOCS = Path(__file__).parents[2] / "docs"
BLOCKS = re.findall(r"```python\n(.*?)```", (DOCS / "models.md").read_text("utf-8"), re.DOTALL)
ROW, SUBCLASS, BUS, TRIAL = BLOCKS[:4]


@pytest.fixture(autouse=True)
def restore():
    yield
    library.use(library.BUILT_IN)


def _read(tmp_path, text, name="part.py"):
    path = tmp_path / name
    path.write_text(text, "utf-8")
    (kind,) = user.read(path)
    return kind


def _volts(family, name, temperature):
    return family.volts({"temperature": temperature}, family.by_name(name))


def test_a_row(tmp_path):
    family = _read(tmp_path, ROW)
    assert _volts(family, "TMP37", 25) == pytest.approx(0.5)


def test_a_subclass_follows_the_datasheets_table(tmp_path):
    family = _read(tmp_path, SUBCLASS)
    for celsius, volts in ((-50, 1.299), (0, 1.034), (30, 0.871), (100, 0.476), (150, 0.183)):
        assert _volts(family, "LMT84", celsius) == pytest.approx(volts, abs=0.003)


def test_a_sensor_on_a_bus_and_how_it_is_tried(tmp_path, monkeypatch):
    _read(tmp_path, BUS, "light.py")
    monkeypatch.chdir(tmp_path)
    exec(compile(TRIAL, "models.md", "exec"), {})


def test_the_file_to_copy():
    (kind,) = user.read(DOCS / "part_template.py")
    bench = Bench(kind, {"KiSim.Part": "EXAMPLE2", "KiSim.Temperature": "-3"}, supply=3.3)
    bus = I2cMaster(bench)
    assert bus.registers(0x40, 0x0F, 1) == b"\x52"
    assert bus.registers(0x40, 0x00, 1) == bytes([256 - 6])
    assert bus.write(0x40, [1, 0xAB]) and bus.registers(0x40, 1, 1) == b"\xab"


@pytest.mark.parametrize("page", [*DOCS.glob("*.md"), DOCS.parent / "CONTRIBUTING.md"], ids=str)
def test_links_between_the_pages_lead_somewhere(page):
    def anchors(path):
        titles = re.findall(r"^#+ (.+)$", path.read_text("utf-8"), re.MULTILINE)
        return {re.sub(r"[^\w\- ]", "", t.lower()).replace(" ", "-") for t in titles}

    for target in re.findall(r"\]\(([^)\s]+)\)", page.read_text("utf-8")):
        if "://" in target:
            continue
        file, _, anchor = target.partition("#")
        path = (page.parent / file) if file else page
        assert path.exists(), f"{page.name}: {target}"
        assert not anchor or anchor in anchors(path), f"{page.name}: {target}"
