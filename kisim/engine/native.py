"""KiSim's own compiled code, if there is any on this computer: the library that native/source.c
builds. Set KISIM_NATIVE to its path, or install the kisim-native package.

It only makes circuits with chips run faster. Without it, Python does the same.
"""

from __future__ import annotations

import ctypes
import functools
import os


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
        return ctypes.CDLL(str(path))
    except OSError:
        return None
