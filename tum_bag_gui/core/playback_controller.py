import math

import numpy as np

PLAYBACK_MODES = {"speed", "fps", "max"}
FRAME_POLICIES = {"realtime-skip", "every-frame"}


def frame_interval_ms(current_time: float, next_time: float, rate: float) -> int:
    if rate <= 0:
        raise ValueError("Playback rate must be positive")
    delta = next_time - current_time
    if not math.isfinite(delta) or delta <= 0:
        delta = 0.033
    return int(max(1, min(1000, round(delta * 1000.0 / rate))))


def playback_interval_ms(
    current_time: float,
    next_time: float,
    mode: str,
    rate: float,
    fps_limit: float,
) -> int:
    if mode not in PLAYBACK_MODES:
        raise ValueError(f"Unsupported playback mode: {mode}")
    if mode == "speed":
        return frame_interval_ms(current_time, next_time, rate)
    if mode == "fps":
        if not math.isfinite(fps_limit) or fps_limit <= 0:
            raise ValueError("FPS limit must be positive")
        return int(max(1, min(1000, round(1000.0 / fps_limit))))
    return 0


def target_playback_fps(
    source_fps: float | None,
    mode: str,
    rate: float,
    fps_limit: float,
) -> float | None:
    if mode == "max":
        return None
    if mode == "fps":
        return float(fps_limit)
    if source_fps is None:
        return None
    return float(source_fps * rate)


def monotonic_playback_times(timestamps: np.ndarray) -> np.ndarray:
    """Return strictly increasing finite times suitable for playback scheduling."""
    values = np.asarray(timestamps, dtype=np.float64)
    if values.ndim != 1:
        raise ValueError("Playback timestamps must be one-dimensional")
    if values.size == 0:
        return values.copy()
    result = np.empty_like(values)
    first = float(values[0])
    result[0] = first if math.isfinite(first) else 0.0
    for index in range(1, len(values)):
        value = float(values[index])
        if not math.isfinite(value) or value <= result[index - 1]:
            value = result[index - 1] + 0.033
        result[index] = value
    return result


def realtime_target_index(
    playback_times: np.ndarray,
    anchor_index: int,
    elapsed_seconds: float,
    rate: float,
) -> int:
    if rate <= 0 or not math.isfinite(rate):
        raise ValueError("Playback rate must be positive")
    if elapsed_seconds < 0 or not math.isfinite(elapsed_seconds):
        elapsed_seconds = 0.0
    times = np.asarray(playback_times, dtype=np.float64)
    if times.ndim != 1 or times.size == 0:
        raise ValueError("Playback timestamps must be a non-empty vector")
    anchor = max(0, min(int(anchor_index), len(times) - 1))
    target_time = float(times[anchor]) + elapsed_seconds * rate
    return int(max(anchor, min(len(times) - 1, np.searchsorted(times, target_time, side="right") - 1)))
