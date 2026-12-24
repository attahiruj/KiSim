"""KiSim's compiled code. kisim/engine/native.py loads it with ctypes."""

from pathlib import Path


def path() -> Path:
    """The compiled library."""
    (library,) = Path(__file__).parent.glob("kisim.[sd]*")
    return library
