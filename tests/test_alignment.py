import numpy as np
import pytest

from tum_bag_gui.tum.alignment import AlignmentError, apply_se3, estimate_se3_umeyama


def test_umeyama_se3_recovers_rotation_and_translation_without_scale():
    source = np.array(
        [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    )
    expected_rotation = np.array([[0.0, -1.0, 0.0], [1.0, 0.0, 0.0], [0.0, 0.0, 1.0]])
    expected_translation = np.array([4.0, -2.0, 1.5])
    target = (expected_rotation @ source.T).T + expected_translation

    alignment = estimate_se3_umeyama(source, target)

    np.testing.assert_allclose(alignment.rotation, expected_rotation, atol=1e-12)
    np.testing.assert_allclose(alignment.translation, expected_translation, atol=1e-12)
    np.testing.assert_allclose(apply_se3(source, alignment), target, atol=1e-12)
    assert alignment.matched_pairs == 4
    assert np.linalg.det(alignment.rotation) == pytest.approx(1.0)


def test_umeyama_se3_rejects_degenerate_collinear_points():
    source = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [2.0, 0.0, 0.0]])
    with pytest.raises(AlignmentError, match="Degenerate covariance rank"):
        estimate_se3_umeyama(source, source + 1.0)


def test_umeyama_se3_requires_three_pairs():
    source = np.array([[0.0, 0.0, 0.0], [1.0, 1.0, 0.0]])
    with pytest.raises(AlignmentError, match="at least 3"):
        estimate_se3_umeyama(source, source)
