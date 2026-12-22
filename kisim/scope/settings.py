"""What the scope's knobs are set to, and where they are kept between runs.

Settings are kept per user, for each schematic and scope reference, next to the panel's
position (see kisim.ui.panel.settings_path), so a scope opens as it was left.
"""

from __future__ import annotations

import json
import math
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

COUPLINGS = ("DC", "AC", "GND")
TRIGGER_MODES = ("auto", "normal", "single")
MATHS = ("off", "A+B", "A-B", "A*B")


@dataclass
class Channel:
    shown: bool = True
    volts_per_div: float = 1.0
    position: float = 0.0  # divisions the trace is moved up
    coupling: str = "DC"
    inverted: bool = False


MOST_CHANNELS_KEPT = 64  # channel names remembered per scope, as probes come and go


class Channels(dict):
    """Each channel's settings by name, such as "A" or "TP1". A new name gets the defaults."""

    def __missing__(self, name: str) -> Channel:
        channel = self[name] = Channel()
        return channel


@dataclass
class Settings:
    channels: dict[str, Channel] = field(default_factory=Channels)
    time_per_div: float = 1e-3
    trigger_at: float = 0.5  # where the trigger sits across the screen, 0 left to 1 right
    delay: float = 0.0  # seconds the screen is panned: below 0 shows earlier, above 0 later
    trigger_source: str = ""  # a channel's name; "" or a missing channel means the first
    trigger_rising: bool = True
    trigger_level: float = 0.0
    trigger_mode: str = "auto"
    running: bool = True  # False holds the screen
    math: str = "off"  # A and B stand for the first and second channels
    xy: bool = False  # plots the second channel against the first instead of against time
    cursors: bool = False
    cursor_times: tuple[float, float] = (0.3, 0.7)  # across the screen, 0 to 1
    geometry: str = ""  # the window's size and place, as Tk gives it

    def to_json(self) -> dict:
        data = asdict(self)
        data["channels"] = dict(data["channels"])
        data["cursor_times"] = list(self.cursor_times)
        return data

    @classmethod
    def from_json(cls, data: dict) -> Settings:
        """Settings from saved data. Anything missing or unreadable keeps its default."""
        settings = cls()
        if not isinstance(data, dict):
            return settings
        known = {f.name for f in fields(cls)} - {"channels"}
        for name in known:
            if name not in data:
                continue
            default = getattr(settings, name)
            value = data[name]
            if name == "cursor_times":
                try:
                    a, b = (float(x) for x in value)
                    settings.cursor_times = (a, b)
                except (TypeError, ValueError):
                    pass
            elif isinstance(value, type(default)) or (
                isinstance(default, float) and isinstance(value, int)
            ):
                setattr(settings, name, type(default)(value))
        saved_channels = data.get("channels")
        if not isinstance(saved_channels, dict):
            saved_channels = {}
        for name, saved in list(saved_channels.items())[:MOST_CHANNELS_KEPT]:
            if isinstance(name, str) and 0 < len(name) <= 40 and isinstance(saved, dict):
                channel = settings.channels[name]
                for key in ("shown", "volts_per_div", "position", "coupling", "inverted"):
                    default = getattr(channel, key)
                    value = saved.get(key, default)
                    if isinstance(value, type(default)) or (
                        isinstance(default, float) and isinstance(value, int)
                    ):
                        setattr(channel, key, type(default)(value))
        settings._clean()
        return settings

    def _clean(self) -> None:
        if len(self.trigger_source) > 40:
            self.trigger_source = ""
        if self.trigger_mode not in TRIGGER_MODES:
            self.trigger_mode = "auto"
        if self.math not in MATHS:
            self.math = "off"
        self.trigger_at = min(max(self.trigger_at, 0.0), 1.0)
        if not math.isfinite(self.delay):
            self.delay = 0.0
        if self.time_per_div <= 0:
            self.time_per_div = 1e-3
        for channel in self.channels.values():
            if channel.coupling not in COUPLINGS:
                channel.coupling = "DC"
            if channel.volts_per_div <= 0:
                channel.volts_per_div = 1.0


def settings_file() -> Path:
    from kisim.ui.panel import settings_path

    return settings_path().with_name("scopes.json")


def load(key: str, path: Path | None = None) -> Settings:
    """The saved settings for `key`, such as "<schematic path>#SC1", or the defaults."""
    try:
        data = json.loads((path or settings_file()).read_text())
        return Settings.from_json(data.get(key, {}))
    except (OSError, ValueError, AttributeError):
        return Settings()


def save(key: str, settings: Settings, path: Path | None = None) -> None:
    path = path or settings_file()
    try:
        data = json.loads(path.read_text())
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        data = {}
    data[key] = settings.to_json()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_text(json.dumps(data, indent=1) + "\n")
        os.replace(temporary, path)
    except OSError:
        pass  # a read-only home just means the scope forgets
