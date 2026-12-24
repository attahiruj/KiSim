"""What the scope's screen shows, decided from the recording and the settings, without drawing.

Each update picks the stretch of time the screen covers: around the latest trigger, or the most
recent stretch when nothing triggers in auto mode, or when the time base is slow enough to roll.
settings.delay pans it from there, earlier or later. In normal mode, and in single mode until
it triggers, the last frame stays while waiting. Those two miss nothing between updates, however
short the screen. A single shot takes the first trigger after it was asked for. Then each trace
is coupled, inverted and combined into the math trace as the settings ask.

The recording behind the last frame is kept, so rewindow() can zoom and pan straight away, from
what is already there, and a held screen can be explored: hold() gives it a longer recording.

A channel is a net against ground, or one net against another, such as a differential probe's.
The math trace and XY mode use the first two channels, which settings call A and B.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from kisim.scope import analysis
from kisim.scope.analysis import DIVISIONS_X
from kisim.scope.capture import Record
from kisim.scope.settings import Channel, Settings

ROLL_FROM = 0.05  # seconds per division from which auto mode rolls instead of triggering
FETCH_SCREENS = 3  # screens of recording each update looks through for a trigger
KEEP_SCREENS = 10  # screens of recording kept, to pan back through once the screen is held
MATH = "M"  # the math trace's name

# What the screen is doing, as shown in the window
TRIGGERED, AUTO, ROLL, WAITING, STOPPED = "Trig'd", "Auto", "Roll", "Waiting", "Stopped"


@dataclass
class Frame:
    start: float  # simulated seconds at the screen's left edge
    span: float  # seconds across the screen
    times: list[float]
    values: dict[str, list[float]]  # each channel's voltages, as recorded
    trigger: float | None = None  # when it triggered, if it did
    status: str = AUTO
    shown: dict[str, list[float]] = field(default_factory=dict)  # after coupling and math


class Display:
    def __init__(self, channels: dict[str, str | tuple[str, str]]):
        """`channels` maps each channel, such as "A" or "TP1", in order, to the net it watches,
        or to a pair of nets for the voltage between them."""
        self.channels: dict[str, tuple[str, str]] = {
            name: (nets, "") if isinstance(nets, str) else tuple(nets)
            for name, nets in channels.items()
        }
        self.frame: Frame | None = None
        self._record: Record | None = None  # what the frame was cut from
        # In normal and single mode, triggers up to here have been looked for already
        self._searched: float | None = None
        self._anchor = 0.0  # the trigger's time, or the right edge's when it did not trigger

    @property
    def names(self) -> list[str]:
        return list(self.channels)

    def source(self, settings: Settings) -> str | None:
        """The channel the trigger watches: the one chosen, or else the first."""
        if settings.trigger_source in self.channels:
            return settings.trigger_source
        return next(iter(self.channels), None)

    def since(self, settings: Settings, now: float) -> float:
        """The simulated time from which an update at `now` needs the recording: enough to find a
        trigger and show around it, panned as far as the screen is."""
        span = settings.time_per_div * DIVISIONS_X
        start = now - FETCH_SCREENS * span
        if self._searched is not None:
            start = min(start, self._searched - span)
        return max(start - abs(settings.delay), 0.0)

    def kept(self, settings: Settings) -> float:
        """Seconds of recording to keep, so that a held screen can pan back through them."""
        return KEEP_SCREENS * settings.time_per_div * DIVISIONS_X + abs(settings.delay)

    def most_delay(self, settings: Settings) -> float:
        """How far the screen may pan either way, in seconds."""
        return (KEEP_SCREENS - 1) * settings.time_per_div * DIVISIONS_X

    def update(self, record: Record, settings: Settings) -> Frame | None:
        """The frame to show now. May set settings.running to False, when a single shot has
        triggered."""
        if not settings.running:
            self._searched = None
            return self._held(settings, STOPPED)
        if len(record.times) < 2:
            return self._held(settings, WAITING)

        span = settings.time_per_div * DIVISIONS_X
        before = settings.trigger_at * span
        after = span - before
        trigger = None
        if settings.trigger_mode == "auto" and settings.time_per_div >= ROLL_FROM:
            self._searched = None
            anchor, status = record.end, ROLL
        else:
            trigger = self._trigger(record, settings, before, after, span)
            if trigger is not None:
                anchor, status = trigger, TRIGGERED
            elif settings.trigger_mode == "auto":
                anchor, status = record.end, AUTO
            else:
                return self._held(settings, WAITING)
        if trigger is not None and settings.trigger_mode == "single":
            settings.running = False
            self._searched = None

        self._record, self._anchor = record, anchor
        # Nothing is recorded after the latest sample, so an untriggered screen cannot pan later
        delay = settings.delay if trigger is not None else min(settings.delay, 0.0)
        self.frame = self._cut(start=self._start(settings, trigger, delay), span=span,
                               trigger=trigger, status=status)  # fmt: skip
        self.shape(settings)
        return self.frame

    def rewindow(self, settings: Settings) -> Frame | None:
        """The last frame again, zoomed and panned as `settings` now say, from the recording it
        was cut from, without waiting for the next update."""
        frame = self.frame
        if frame is None or self._record is None:
            return frame
        span = settings.time_per_div * DIVISIONS_X
        start = self._start(settings, frame.trigger, settings.delay)
        self.frame = self._cut(start, span, frame.trigger, frame.status)
        self.shape(settings)
        return self.frame

    def hold(self, record: Record) -> None:
        """Keep `record`, a longer recording that includes the last frame's, to pan and zoom
        through while the screen is held."""
        if self._record is not None and len(record.times) > len(self._record.times):
            self._record = record

    def _start(self, settings: Settings, trigger: float | None, delay: float) -> float:
        """The screen's left edge: the trigger where settings.trigger_at puts it, or else the
        latest stretch, then panned by `delay`."""
        span = settings.time_per_div * DIVISIONS_X
        fraction = settings.trigger_at if trigger is not None else 1.0
        return self._anchor - fraction * span + delay

    def _cut(self, start: float, span: float, trigger, status) -> Frame:
        record = self._record
        times: list[float] = []
        values: dict[str, list[float]] = {}
        for name in self.channels:
            recorded = self._recorded(record, name)
            if recorded is not None:
                times, values[name] = analysis.window(record.times, recorded, start, start + span)
        return Frame(start, span, times, values, trigger, status)

    def shape(self, settings: Settings) -> None:
        """Couple, invert and combine the frame's traces as `settings` now say. Call again when
        the settings change while the screen is held."""
        frame = self.frame
        if frame is None:
            return
        shown = {}
        for name, raw in frame.values.items():
            channel = settings.channels[name]
            if channel.shown:
                shown[name] = coupled(frame.times, raw, channel)
        math = combine(settings.math, frame.values, self.names)
        if math is not None:
            shown[MATH] = math
        frame.shown = shown

    def _recorded(self, record: Record, name: str) -> list[float] | None:
        """A channel's whole recording, or None if its nets were not recorded."""
        plus, minus = self.channels[name]
        if plus not in record.values or (minus and minus not in record.values):
            return None
        if not minus:
            return record.values[plus]
        return [p - m for p, m in zip(record.values[plus], record.values[minus])]

    def _trigger(self, record, settings, before, after, span) -> float | None:
        source = self.source(settings)
        recorded = self._recorded(record, source) if source else None
        if recorded is None:
            return None
        # The screen, panned by the delay, must lie within the recording. Look back no further
        # than two screens beyond that: older triggers are not worth showing.
        delay = settings.delay
        single = settings.trigger_mode == "single"
        latest = min(record.end - after - delay, record.end)
        earliest = latest - 2 * span
        if settings.trigger_mode == "auto":
            self._searched = None
        else:
            if self._searched is None and single:
                self._searched = record.end  # asked for just now: nothing earlier will do
            elif self._searched is not None and self._searched > record.end:
                self._searched = record.start  # the simulation started again
            if self._searched is not None:
                earliest = self._searched if single else min(earliest, self._searched)
            self._searched = max(latest, self._searched or 0.0)
        if not single:  # which shows its one trigger even if the screen starts before the run
            earliest = max(earliest, record.start + before - delay)
        return analysis.find_trigger(
            record.times, recorded, settings.trigger_level, settings.trigger_rising,
            earliest, latest, first=single,
        )  # fmt: skip

    def _held(self, settings: Settings, status: str) -> Frame | None:
        if self.frame is not None:
            self.frame.status = status
            self.shape(settings)
        return self.frame


def coupled(times: list[float], values: list[float], channel: Channel) -> list[float]:
    """A channel's values as its coupling and inversion show them."""
    if channel.coupling == "GND":
        return [0.0] * len(values)
    if channel.coupling == "AC":
        mean = analysis.measure(times, values).get("mean", 0.0)
        values = [v - mean for v in values]
    if channel.inverted:
        values = [-v for v in values]
    return list(values)


def combine(
    math: str, values: dict[str, list[float]], names: list[str] | None = None
) -> list[float] | None:
    """The math trace, such as A+B, from the channels' recorded values, or None. A and B are
    the first two of `names`, the channels in order."""
    first, second = ((names or ["A", "B"]) + ["", ""])[:2]
    if math == "off" or first not in values or second not in values:
        return None
    a, b = values[first], values[second]
    operation = {
        "A+B": lambda x, y: x + y,
        "A-B": lambda x, y: x - y,
        "A*B": lambda x, y: x * y,
    }[math]
    return [operation(x, y) for x, y in zip(a, b)]


def math_label(math: str, names: list[str]) -> str:
    """The math trace's name with the channels it uses, such as "TP1−TP2" for A-B."""
    first, second = ((names or ["A", "B"]) + ["A", "B"])[:2]
    symbol = {"A+B": "+", "A-B": "\u2212", "A*B": "\u00d7"}.get(math, "")
    return f"{first}{symbol}{second}" if symbol else math
