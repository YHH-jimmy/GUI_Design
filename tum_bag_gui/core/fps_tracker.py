from collections import deque
import time
from typing import Callable

import numpy as np


def estimate_source_fps(timestamps: np.ndarray) -> float | None:
    values = np.asarray(timestamps, dtype=np.float64)
    if values.size < 2:
        return None
    intervals = np.diff(values)
    valid = intervals[np.isfinite(intervals) & (intervals > 0.0)]
    if valid.size == 0:
        return None
    median_interval = float(np.median(valid))
    return None if median_interval <= 0.0 else 1.0 / median_interval


class PlaybackFpsTracker:
    """Rolling observed FPS over recently displayed video frames."""

    def __init__(
        self,
        window_seconds: float = 2.0,
        clock: Callable[[], float] | None = None,
    ):
        if window_seconds <= 0.0:
            raise ValueError("window_seconds must be positive")
        self.window_seconds = float(window_seconds)
        self._clock = clock or time.perf_counter
        self._display_times: deque[float] = deque()

    def reset(self) -> None:
        self._display_times.clear()

    def record_frame(self) -> float:
        now = float(self._clock())
        self._display_times.append(now)
        return self._fps_at(now)

    def current_fps(self) -> float:
        if not self._display_times:
            return 0.0
        return self._fps_at(float(self._clock()))

    def _fps_at(self, now: float) -> float:
        cutoff = now - self.window_seconds
        while self._display_times and self._display_times[0] < cutoff:
            self._display_times.popleft()
        if len(self._display_times) < 2:
            return 0.0
        elapsed = self._display_times[-1] - self._display_times[0]
        return 0.0 if elapsed <= 0.0 else (len(self._display_times) - 1) / elapsed
