import numpy as np
import pytest

from tum_bag_gui.core.error_metrics import compute_error_statistics, translation_error


def test_translation_errors():
    vector, magnitude = translation_error(np.zeros(3), np.zeros(3))
    np.testing.assert_allclose(vector, [0, 0, 0])
    assert magnitude == 0.0
    vector, magnitude = translation_error(np.zeros(3), np.array([1, 2, 2]))
    np.testing.assert_allclose(vector, [1, 2, 2])
    assert magnitude == pytest.approx(3.0)


def test_statistics():
    stats = compute_error_statistics(np.array([0.0, 3.0, 4.0, np.nan]))
    assert stats.matched_poses == 3
    assert stats.mean == pytest.approx(7 / 3)
    assert stats.rmse == pytest.approx(np.sqrt(25 / 3))
    assert stats.maximum == 4.0


def test_empty_statistics():
    stats = compute_error_statistics(np.array([np.nan]))
    assert stats.matched_poses == 0
    assert stats.mean is None and stats.rmse is None and stats.maximum is None
