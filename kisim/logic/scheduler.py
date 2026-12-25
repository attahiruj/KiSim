"""Events in simulated time, run in order. Beside them go runners: things that are always busy,
such as a processor, and so run in stretches from one event to the next."""

from __future__ import annotations

import heapq
import itertools
import math
from collections.abc import Callable
from typing import Protocol

BUSIEST = 10_000  # events at one instant before deciding that they never end
APART = 10e-6  # seconds two runners may get apart, and so see each other's changes late.
# LATE in native/avr.h goes with it


class LogicError(Exception):
    """A model that cannot go on, in words for the user."""


class Event:
    __slots__ = ("action", "time")

    def __init__(self, time: float, action: Callable[[], None]):
        self.time = time
        self.action: Callable[[], None] | None = action

    def cancel(self) -> None:
        self.action = None


class Runner(Protocol):
    time: float  # how far it has run

    def run(self, until: float) -> None:
        """Go on from `time`, up to `until`. May stop sooner, if it set an event for then."""


class Scheduler:
    def __init__(self):
        self.runners: list[Runner] = []
        self.now = 0.0
        self._queue: list[tuple[float, int, Event]] = []
        self._order = itertools.count()  # events at the same time run as they were added
        self._at_once = 0

    def at(self, time: float, action: Callable[[], None]) -> Event:
        event = Event(max(time, self.now), action)
        heapq.heappush(self._queue, (event.time, next(self._order), event))
        return event

    def next_time(self) -> float | None:
        while self._queue and self._queue[0][2].action is None:
            heapq.heappop(self._queue)
        return self._queue[0][0] if self._queue else None

    def run_next(self, limit: float) -> bool:
        """Run the next event if it is due by `limit`. Whether there was one. Runners get as far
        as that event, or `limit`."""
        if self.runners:
            self._run_beside(limit)
        time = self.next_time()
        if time is None or time > limit:
            return False
        _, _, event = heapq.heappop(self._queue)
        self._at_once = self._at_once + 1 if time == self.now else 0
        if self._at_once > BUSIEST:
            raise LogicError("chips keep changing each other's pins without end")
        self.now = max(self.now, time)
        action, event.action = event.action, None
        action()
        return True

    def _run_beside(self, limit: float) -> None:
        while self.runners:
            time = self.next_time()
            until = limit if time is None else min(time, limit)
            runner = min(self.runners, key=lambda r: r.time)
            if runner.time >= until - 1e-12:
                return
            apart = APART if len(self.runners) > 1 else math.inf
            runner.run(min(until, runner.time + apart))

    def run(self, until: float) -> None:
        """Run every event up to and including `until`, and move the time there."""
        while self.run_next(until):
            pass
        self.now = max(self.now, until)
