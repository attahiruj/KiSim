from kisim.session import state


def test_round_trip_and_stop(tmp_path):
    path = tmp_path / "p.kisim.json"
    parts = {"uuid": {"i": 0.009, "pressed": True}}
    state.write(path, "me", True, parts)
    assert state.read(path)["parts"] == parts
    assert not state.should_stop(path, "me")
    assert state.should_stop(path, "someone else")
    assert state.request_stop(path)
    assert state.should_stop(path, "me")
    assert not state.request_stop(path)


def test_missing_or_damaged_file_is_harmless(tmp_path):
    path = tmp_path / "p.kisim.json"
    for content in (None, "", "{", "[]", '{"version": 99}'):
        if content is not None:
            path.write_text(content)
        assert state.read(path) is None
        assert not state.should_stop(path, "me")
        assert not state.request_stop(path)


def test_is_active_needs_a_live_process(tmp_path):
    path = tmp_path / "p.kisim.json"
    assert not state.is_active(path)
    state.write(path, "me", True, {})
    assert state.is_active(path)  # this test process is alive
    data = state.read(path)
    data["pid"] = 2**22 + 12345  # no such process: KiSim crashed
    path.write_text(__import__("json").dumps(data))
    assert not state.is_active(path)
    state.write(path, "me", False, {})
    assert not state.is_active(path)


def test_pause_toggles_only_while_running(tmp_path):
    path = tmp_path / "p.kisim.json"
    assert state.toggle_pause(path) is None
    state.write(path, "me", True, {"u": {"i": 1.0}})
    assert state.toggle_pause(path) is True
    assert state.is_paused(path)
    assert state.read(path)["parts"] == {"u": {"i": 1.0}}
    assert state.toggle_pause(path) is False
    assert not state.is_paused(path)
    state.write(path, "me", False, {})
    assert state.toggle_pause(path) is None


def test_a_project_that_cannot_be_written_keeps_its_state_in_the_settings_folder(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    sheet = tmp_path / "project" / "p.kicad_sch"
    sheet.parent.mkdir()
    assert state.path_for(sheet) == sheet.with_suffix(".kisim.json")
    monkeypatch.setattr(state.os, "access", lambda *_: False)
    path = state.path_for(sheet)
    assert path != state.path_for(sheet.with_name("q.kicad_sch"))
    assert sheet.parent not in path.parents
    state.write(path, "s", True, {})
    assert state.is_active(path)
