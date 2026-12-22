"""Keeping scope settings between runs."""

from kisim.scope import settings


def test_round_trip_and_separate_keys(tmp_path):
    path = tmp_path / "scopes.json"
    first = settings.Settings(time_per_div=2e-4, trigger_source="B", math="A-B")
    first.channels["C"].volts_per_div = 0.05
    first.channels["C"].coupling = "AC"
    first.cursor_times = (0.1, 0.9)
    settings.save("one.kicad_sch#SC1", first, path)
    settings.save("one.kicad_sch#SC2", settings.Settings(), path)
    loaded = settings.load("one.kicad_sch#SC1", path)
    assert loaded == first
    assert settings.load("one.kicad_sch#SC2", path) == settings.Settings()
    assert settings.load("missing", path) == settings.Settings()


def test_bad_saved_values_fall_back_to_defaults():
    loaded = settings.Settings.from_json(
        {
            "time_per_div": "fast", "trigger_source": "Z", "trigger_mode": "sometimes",
            "math": "A/B", "trigger_at": 3, "cursor_times": "x",
            "channels": {"A": {"coupling": "XYZ", "volts_per_div": -1, "shown": False}, "Q": {}},
        }
    )  # fmt: skip
    default = settings.Settings()
    assert loaded.time_per_div == default.time_per_div
    # Any channel name is kept: it may be a probe's. A missing one means the first channel
    assert (loaded.trigger_source, loaded.trigger_mode, loaded.math) == ("Z", "auto", "off")
    assert loaded.trigger_at == 1.0
    assert loaded.channels["A"].coupling == "DC" and loaded.channels["A"].volts_per_div == 1.0
    assert loaded.channels["A"].shown is False


def test_channels_are_kept_by_any_name_and_new_ones_get_defaults():
    first = settings.Settings()
    first.channels["TP12"].volts_per_div = 0.2
    loaded = settings.Settings.from_json(first.to_json())
    assert loaded.channels["TP12"].volts_per_div == 0.2
    assert loaded.channels["TP3"].volts_per_div == 1.0  # never seen: defaults
    many = {"channels": {f"TP{i}": {} for i in range(100)}, "trigger_source": "x" * 41}
    loaded = settings.Settings.from_json(many)
    assert len(loaded.channels) == settings.MOST_CHANNELS_KEPT and loaded.trigger_source == ""
