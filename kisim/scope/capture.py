"""Samples of some nets over simulated time, recorded while a transient simulation runs.

ngspice's thread appends; the scope's window reads copies. Only the most recent `keep` seconds
are kept, and samples closer together than `keep` / RESOLUTION are skipped, so memory stays
bounded however long the run and whatever the time base. The latest LEAST samples are kept
however old they are, so that a window that looks many times slower than the screen is long
still sees all that happened since its last look.
"""

from __future__ import annotations

import threading
from array import array
from dataclasses import dataclass

RESOLUTION = 100_000  # samples kept at most per `keep` seconds
LEAST = 50_000  # samples kept at least: several looks' worth at ngspice's fastest


@dataclass(frozen=True)
class Record:
    """A copy of what a Capture holds: times, and each net's values at those times."""

    times: array
    values: dict[str, array]

    @property
    def start(self) -> float:
        return self.times[0] if self.times else 0.0

    @property
    def end(self) -> float:
        return self.times[-1] if self.times else 0.0


class Capture:
    def __init__(self, nets: list[str], keep: float = 0.1, least: int = LEAST):
        self.nets = list(nets)
        self._lock = threading.Lock()
        self._keep = keep
        self._least = least
        self._times = array("d")
        self._values = [array("d") for _ in self.nets]
        self._first = 0  # index of the oldest sample still kept

    @property
    def keep(self) -> float:
        return self._keep

    @keep.setter
    def keep(self, seconds: float) -> None:
        with self._lock:
            self._keep = max(seconds, 1e-9)

    def append(self, time: float, values: list[float]) -> None:
        """Add one sample: `values` are the nets' voltages, in the order of `nets`."""
        with self._lock:
            times = self._times
            if len(times) > self._first and time - times[-1] < self._keep / RESOLUTION:
                return
            times.append(time)
            for column, value in zip(self._values, values):
                column.append(value)
            oldest = time - self._keep
            first = self._first
            while first < len(times) - max(self._least, 1) and times[first] < oldest:
                first += 1
            self._first = first
            if first > 4096 and first > len(times) // 2:
                del times[:first]
                for column in self._values:
                    del column[:first]
                self._first = 0

    def record(self, since: float | None = None) -> Record:
        """A copy of the samples kept, or of those from `since` on."""
        with self._lock:
            first = self._first
            if since is not None:
                first = _search(self._times, since, first)
            times = self._times[first:]
            values = {net: column[first:] for net, column in zip(self.nets, self._values)}
        return Record(times, values)

    def clear(self) -> None:
        with self._lock:
            del self._times[:]
            for column in self._values:
                del column[:]
            self._first = 0


def _search(times: array, value: float, low: int) -> int:
    """The first index from `low` whose time is at least `value`."""
    high = len(times)
    while low < high:
        middle = (low + high) // 2
        if times[middle] < value:
            low = middle + 1
        else:
            high = middle
    return low
