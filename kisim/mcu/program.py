"""The program in one microcontroller, shared between the user's side, which chooses its file and
talks to its serial port, and the chip in the running simulation, which is in another thread and
is made afresh at every power-up and restart.

Only appends to and pops from deques, and sets whole attributes, so it needs no lock.
"""

from __future__ import annotations

import collections
import time
from collections.abc import Callable
from pathlib import Path

from kisim.mcu import firmware
from kisim.mcu.firmware import FirmwareError, Image

SETTLED = 0.5  # seconds a file must stay as it is before it is read again
MOST_SERIAL = 1000  # pieces of serial output kept for a window that is not looking

NO_PROGRAM = "No program"


class Program:
    def __init__(self, check: Callable[[Image], None]):
        """`check` raises FirmwareError if an Image is not for this chip."""
        self._check = check
        self.path: Path | None = None
        self.image: Image | None = None
        self.loads = 0  # goes up with each program loaded, and each reset asked for
        self.error = ""  # why the file last tried could not be used
        self.state = NO_PROGRAM  # what the chip is doing, set by its model
        self.sent: collections.deque[bytes] = collections.deque(maxlen=MOST_SERIAL)
        self.typed: collections.deque[bytes] = collections.deque()
        self._seen: tuple[int, int] | None = None  # the file's time and size when read
        self._changing: tuple[tuple[int, int] | None, float] | None = None

    def load(self, path: Path) -> None:
        """Run the program in `path` from now on, and again whenever the file changes. Raises
        FirmwareError, and keeps the program there is, if it cannot be used."""
        stamp = _stamp(path)
        image = firmware.read(path)
        self._check(image)
        self.path, self._seen, self._changing = path, stamp, None
        self.image, self.error = image, ""
        self.loads += 1

    def expect(self, path: Path, error: str) -> None:
        """Wait for a file that could not be loaded to be put right."""
        self.path, self.error, self._seen = path, error, _stamp(path)

    def refresh(self, now: float | None = None) -> bool:
        """Load the file again if it changed and has settled. Whether anything came of that."""
        if self.path is None:
            return False
        now = time.monotonic() if now is None else now
        stamp = _stamp(self.path)
        if stamp is None or stamp == self._seen:
            self._changing = None  # gone, as compilers do before writing it, or unchanged
            return False
        if self._changing is None or self._changing[0] != stamp:
            self._changing = (stamp, now)
            return False
        if now - self._changing[1] < SETTLED:
            return False
        try:
            self.load(self.path)
        except FirmwareError as error:
            self.error, self._seen, self._changing = str(error), stamp, None
        return True

    def reset(self) -> None:
        """Start the program again, as the chip's reset pin does."""
        self.loads += 1

    def send(self, data: bytes) -> None:
        """Type into its serial port."""
        self.typed.append(data)

    def received(self) -> bytes:
        """What its serial port sent since the last call."""
        found = []
        while self.sent:
            found.append(self.sent.popleft())
        return b"".join(found)


def _stamp(path: Path) -> tuple[int, int] | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    return stat.st_mtime_ns, stat.st_size
