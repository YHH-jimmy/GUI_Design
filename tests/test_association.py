import numpy as np
import pytest

from tum_bag_gui.tum.association import associate_nearest


def associate(timestamps, target, max_dt=0.05):
    timestamps = np.asarray(timestamps, dtype=float)
    positions = np.column_stack((timestamps, timestamps * 0, timestamps * 0)) if len(timestamps) else np.empty((0, 3))
    quaternions = np.tile([0.0, 0.0, 0.0, 1.0], (len(timestamps), 1))
    return associate_nearest(timestamps, positions, quaternions, target, max_dt)


def test_exact_timestamp():
    result = associate([1.0, 2.0], 2.0)
    assert result.matched and result.index == 1 and result.time_difference == pytest.approx(0.0)


def test_previous_pose_is_nearer():
    assert associate([1.0, 2.0], 1.4, 1.0).index == 0


def test_next_pose_is_nearer():
    assert associate([1.0, 2.0], 1.6, 1.0).index == 1


def test_tie_prefers_previous_pose():
    assert associate([1.0, 2.0], 1.5, 1.0).index == 0


def test_rejects_pose_beyond_threshold():
    assert not associate([1.0, 2.0], 1.5, 0.1).matched


def test_empty_trajectory():
    assert not associate([], 1.0).matched


def test_single_pose():
    assert associate([1.0], 1.01).index == 0
