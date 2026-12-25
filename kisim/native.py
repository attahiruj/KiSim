"""KiSim's own compiled code, if there is any for this computer: the library that native/build.py
makes from native/. KiSim's packages carry it in kisim/compiled. Set KISIM_NATIVE to use another.

Microcontrollers need it. Other chips only run faster with it: without, Python does the same.
"""

from __future__ import annotations

import ctypes
import functools
import os
import platform
from pathlib import Path

VERSION = 4  # as in native/kisim.c
SUFFIX = {"Windows": ".dll", "Darwin": ".dylib"}.get(platform.system(), ".so")
BUNDLED = (
    Path(__file__).parent
    / "compiled"
    / f"kisim-{platform.system()}-{platform.machine()}{SUFFIX}".lower()
)

# Given the time and the next step's length, returns the length to take instead
StepListener = ctypes.CFUNCTYPE(ctypes.c_double, ctypes.c_double, ctypes.c_double)


@functools.lru_cache(maxsize=1)
def library() -> ctypes.CDLL | None:
    try:
        found = ctypes.CDLL(os.environ.get("KISIM_NATIVE") or str(BUNDLED))
        if found.kisim_version() != VERSION:
            return None
    except (OSError, AttributeError):  # not for this computer, or not KiSim's
        return None
    found.kisim_set_listener.argtypes = [StepListener]
    found.kisim_set_listener.restype = None
    return found
