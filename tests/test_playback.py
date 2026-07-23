import pytest
import numpy as np

from tum_bag_gui.core.playback_controller import (
    frame_interval_ms,
    monotonic_playback_times,
    playback_interval_ms,
    realtime_target_index,
    target_playback_fps,
)


def test_uses_timestamp_delta_and_rate():
    assert frame_interval_ms(1.0, 1.1, 2.0) == 50


def test_clips_and_falls_back():
    assert frame_interval_ms(1.0, 10.0, 1.0) == 1000
    assert frame_interval_ms(1.0, 1.0, 1.0) == 33
    assert frame_interval_ms(1.0, 1.00001, 1.0) == 1


def test_rejects_invalid_rate():
    with pytest.raises(ValueError):
        frame_interval_ms(0, 1, 0)


def test_playback_modes_use_timestamp_fps_or_no_delay():
    assert playback_interval_ms(1.0, 1.1, "speed", 2.0, 60.0) == 50
    assert playback_interval_ms(1.0, 9.0, "fps", 1.0, 50.0) == 20
    assert playback_interval_ms(1.0, 9.0, "max", 1.0, 50.0) == 0
    assert target_playback_fps(30.0, "speed", 4.0, 60.0) == 120.0
    assert target_playback_fps(30.0, "fps", 4.0, 75.0) == 75.0
    assert target_playback_fps(30.0, "max", 4.0, 75.0) is None


def test_realtime_skip_uses_monotonic_timeline_and_searchsorted():
    times = monotonic_playback_times(np.array([10.0, 10.1, 10.1, np.nan, 10.5]))
    assert np.all(np.diff(times) > 0.0)
    assert realtime_target_index(times, 0, elapsed_seconds=0.15, rate=1.0) == 2
    assert realtime_target_index(times, 1, elapsed_seconds=1.0, rate=10.0) == 4
