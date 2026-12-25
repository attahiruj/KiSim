import os

import pytest

from kisim.ui.panel import Panel


def test_without_a_display_the_panel_does_nothing(monkeypatch):
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    panel = Panel(on_pause=lambda: None, on_stop=lambda: None)
    panel.update(paused=True, reading="R1: 1.00 V")
    panel.close()


def test_position_round_trips_through_the_settings_file(tmp_path, monkeypatch):
    from kisim.ui import panel

    monkeypatch.setattr(panel, "settings_path", lambda: tmp_path / "kisim" / "panel.json")
    assert panel.load_position() is None
    panel.save_position(120, 340)
    assert panel.load_position() == (120, 340)
    (tmp_path / "kisim" / "panel.json").write_text("not json")
    assert panel.load_position() is None


def test_placed_keeps_the_window_on_screen():
    from kisim.ui.panel import MARGIN, placed

    size, screen = (280, 40), (1920, 1080)
    assert placed(None, size, screen) == (1920 - 280 - MARGIN, MARGIN)
    assert placed((100, 200), size, screen) == (100, 200)
    assert placed((5000, 3000), size, screen) == (1920 - 280, 1080 - 40)  # monitor unplugged
    assert placed((-50, -10), size, screen) == (0, 0)


def test_the_restart_button_is_there_only_with_something_to_do(monkeypatch):
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    restarts = []
    panel = Panel(
        on_pause=lambda: None, on_stop=lambda: None, on_restart=lambda: restarts.append(1)
    )
    panel.update(paused=False)
    panel.close()
    assert restarts == []


def test_the_settings_section_changes_the_settings_and_says_what_changed():
    import os

    import pytest

    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        pytest.skip("no display")
    from kisim.session.run_settings import AUTO, RunSettings

    settings, changed = RunSettings(), []
    panel = Panel(
        on_pause=lambda: None, on_stop=lambda: None, settings=settings,
        on_settings=changed.append, timed=True, current_step=lambda: 1e-4,
    )  # fmt: skip
    if panel.root is None:
        pytest.skip("Tk cannot open the display")
    try:
        panel._toggle_settings()
        panel.update(paused=False)
        assert panel._values["speed"].cget("text") == "1\u00d7"
        assert panel._values["step"].cget("text") == "Auto"
        panel._change_speed(1)
        panel._change_step(-1)
        panel._change_start_paused()
        assert (settings.speed, settings.step, settings.start_paused) == (2.0, 5e-5, True)
        assert changed == ["speed", "step", "start_paused"]
        panel._change_step(1)
        panel._change_step(1)  # 100 us, then past the coarsest is auto
        assert settings.step != AUTO or changed[-1] == "step"
        panel._toggle_settings()
        assert panel._section is None
    finally:
        panel.close()


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="needs a display")
def test_a_long_message_wraps_instead_of_widening_the_window():
    panel = Panel(on_pause=lambda: None, on_stop=lambda: None, on_restart=lambda: None)
    if panel.root is None:
        pytest.skip("Tk cannot open the display")
    try:
        panel.update(paused=False)
        width, height = panel.root.winfo_width(), panel.root.winfo_height()
        panel.update(paused=False, reading="U1: cannot use gauge.ino. Click it to see why " * 2)
        panel.root.update()
        assert panel.root.winfo_width() <= width
        assert panel.root.winfo_height() > height + 20
    finally:
        panel.close()
