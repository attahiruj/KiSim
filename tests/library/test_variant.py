"""Families, whose part numbers are rows of data."""

import pytest

from kisim import library
from kisim.library import checks
from kisim.library.sensor import Quantity, Resistive
from kisim.library.variant import PART_FIELD, Family, Variant

FAMILIES = [kind for kind in library.KINDS.values() if isinstance(kind, Family)]


@pytest.mark.parametrize("family", FAMILIES, ids=lambda f: f.role)
def test_a_familys_rows_are_distinct_and_every_one_works(family):
    names = [variant.name.lower() for variant in family.variants]
    assert len(set(names)) == len(names)
    symbols = [symbol for variant in family.variants for symbol in variant.stock]
    assert len(set(symbols)) == len(symbols)
    assert len({frozenset(variant.data) for variant in family.variants}) == 1, "rows differ in keys"
    for variant in family.variants:
        if not variant.stock:  # test_kinds checks those with symbols
            assert checks.variant_problems(family, variant) == []


def test_more_variants_leave_the_original_family_alone():
    family = FAMILIES[0]
    extended = family.with_variants([Variant("Extra", {"Mine:Extra"}, **family.variants[0].data)])
    assert "Mine:Extra" in extended.stock
    assert "Mine:Extra" not in family.stock
    assert extended.by_name("extra").name == "Extra"


class _Weather(Resistive):
    role = "weather"
    quantities = (Quantity("heat", "K", 1.0, 0.0, 9.0), Quantity("rain", "mm", 5.0, 0.0, 9.0))


def test_a_sensor_of_several_quantities_changes_the_one_clicked_to():
    kind = _Weather()
    params = kind.sensed(type("Part", (), {"fields": {"KiSim.Rain": "2 mm"}}))
    state = kind.initial_input(params)
    assert kind.clickable
    assert kind.setting(state, params) == "1 K"
    state = kind.adjust(kind.click(state), 2, params)
    assert kind.setting(state, params) == "4 mm"
    state = kind.typed("7", state, params)
    assert kind.values(state, params) == {"heat": 1.0, "rain": 7.0}
    assert kind.setting(kind.click(state), params) == "1 K"
    assert PART_FIELD == "KiSim.Part"
