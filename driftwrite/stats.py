"""Writing statistics for the optional footer."""

from __future__ import annotations

import time
from typing import Callable, Optional

IDLE_GAP = 5.0   # pauses longer than this do not count as writing time


class Session:
    """Tracks typing activity.  WPM counts only time spent actually writing."""

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self.clock = clock
        self.start: Optional[float] = None
        self.last: Optional[float] = None
        self.active = 0.0
        self.chars = 0

    def keystroke(self, nchars: int = 1) -> None:
        t = self.clock()
        if self.start is None:
            self.start = t
        elif self.last is not None and t - self.last <= IDLE_GAP:
            self.active += t - self.last
        self.last = t
        self.chars += nchars

    def wpm(self) -> Optional[float]:
        if self.active < 5.0:      # too little data to say anything honest
            return None
        return (self.chars / 5.0) / (self.active / 60.0)

    def elapsed(self) -> float:
        return 0.0 if self.start is None else self.clock() - self.start


def count_words(blocks: list[tuple]) -> int:
    return sum(len(b[-1].split()) for b in blocks)


def fmt_time(seconds: float) -> str:
    s = int(seconds)
    h, rem = divmod(s, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"
