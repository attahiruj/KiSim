"""Fixtures for the tests of runs."""

import pytest


class _StillMouse:
    """The mouse of whoever runs the tests is theirs: clicking meanwhile must not reach a run."""

    right = False

    def read(self):
        return None

    def close(self):
        pass


@pytest.fixture(autouse=True)
def still_mouse(monkeypatch):
    monkeypatch.setattr("kisim.session.app.Mouse", _StillMouse)
