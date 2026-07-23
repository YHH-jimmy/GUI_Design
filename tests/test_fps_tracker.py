import numpy as np
import pytest

from tum_bag_gui.core.fps_tracker import PlaybackFpsTracker, estimate_source_fps


class SequenceClock:
    def __init__(self, values):
        self._values = iter(values)

    def __call__(self):
        return next(self._values)


def test_estimates_source_fps_from_median_timestamp_interval():
    timestamps = np.array([10.0, 10.1, 10.2, 10.5])
    assert estimate_source_fps(timestamps) == pytest.approx(10.0)


@pytest.mark.parametrize(
    "timestamps",
    [
        np.array([]),
        np.array([1.0]),
        np.array([1.0, 1.0]),
        np.array([2.0, 1.0]),
    ],
)
def test_source_fps_requires_positive_intervals(timestamps):
    assert estimate_source_fps(timestamps) is None


def test_actual_fps_uses_recent_display_window():
    tracker = PlaybackFpsTracker(
        window_seconds=1.0,
        clock=SequenceClock([0.0, 0.1, 0.2, 1.3, 1.4]),
    )
    assert tracker.record_frame() == 0.0
    assert tracker.record_frame() == pytest.approx(10.0)
    assert tracker.record_frame() == pytest.approx(10.0)
    assert tracker.record_frame() == 0.0
    assert tracker.record_frame() == pytest.approx(10.0)


def test_actual_fps_reset_discards_previous_frames():
    tracker = PlaybackFpsTracker(clock=SequenceClock([0.0, 0.1, 1.0]))
    tracker.record_frame()
    assert tracker.record_frame() == pytest.approx(10.0)
    tracker.reset()
    assert tracker.record_frame() == 0.0
