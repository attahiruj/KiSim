"""KiSim's own compiled code, if there is any on this computer: the library that
native/kisim.c builds. Set KISIM_NATIVE to its path, or install the kisim-native package.

It only makes circuits with chips run faster. Without it, Python does the same.
"""

from __future__ import annotations

import ctypes
import functools
import os

# Given the time and the next step's length, returns the length to take instead
StepListener = ctypes.CFUNCTYPE(ctypes.c_double, ctypes.c_double, ctypes.c_double)


@functools.lru_cache(maxsize=1)
def library() -> ctypes.CDLL | None:
    path = os.environ.get("KISIM_NATIVE")
    if not path:
        try:
            import kisim_native
        except ImportError:
            return None
        path = kisim_native.path()
    try:
        found = ctypes.CDLL(str(path))
        found.kisim_set_listener.argtypes = [StepListener]
        found.kisim_set_listener.restype = None
    except (OSError, AttributeError):  # not for this computer, or not from this version
        return None
    return found
