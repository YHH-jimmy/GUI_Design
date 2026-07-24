from pathlib import Path

import numpy as np

from tum_bag_gui.core.synchronizer import Synchronizer, resolve_sync_mode
from tum_bag_gui.tum.trajectory import TumTrajectory


def trajectory(timestamps, x_values):
    timestamps = np.asarray(timestamps, dtype=float)
    positions = np.column_stack((np.asarray(x_values, dtype=float), np.zeros(len(timestamps)), np.zeros(len(timestamps))))
    quaternions = np.tile([0, 0, 0, 1], (len(timestamps), 1)).astype(float)
    return TumTrajectory(timestamps, positions, quaternions, Path("test.tum"), True)


def test_auto_uses_absolute_when_all_ranges_overlap():
    mode = resolve_sync_mode("auto", {"image": np.array([100, 110]), "gt": np.array([99, 105]), "est": np.array([102, 108])})
    assert mode == "absolute"


def test_auto_falls_back_to_relative_without_common_overlap():
    mode = resolve_sync_mode("auto", {"image": np.array([1_000, 1_010]), "gt": np.array([1, 10]), "est": np.array([50, 60])})
    assert mode == "relative"


def test_offsets_are_applied_after_relative_normalization():
    gt = trajectory([10, 11], [0, 1])
    est = trajectory([100, 101], [0, 1])
    sync = Synchronizer(np.array([1_000, 1_001]), gt, est, sync_mode="relative", gt_offset=0.1, estimation_offset=0.1, image_offset=0.1)
    np.testing.assert_allclose(sync.gt_sync_times, [0.1, 1.1])
    result = sync.frame_result(1)
    assert result.gt.matched and result.estimation.matched
    assert result.gt.timestamp == 1.1


def test_origin_alignment_and_statistics():
    gt = trajectory([0, 1], [10, 11])
    est = trajectory([0, 1], [2, 4])
    sync = Synchronizer(np.array([0, 1]), gt, est, alignment="origin")
    np.testing.assert_allclose(sync.estimation_positions[:, 0], [10, 12])
    assert sync.frame_result(0).translation_error == 0.0
    assert sync.frame_result(1).translation_error == 1.0
    assert sync.statistics_up_to(1).matched_poses == 2


def test_evo_style_se3_alignment_uses_timestamp_associated_poses():
    times = np.array([10.0, 11.0, 12.0, 13.0])
    source = np.array(
        [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    )
    rotation = np.array([[0.0, -1.0, 0.0], [1.0, 0.0, 0.0], [0.0, 0.0, 1.0]])
    target = (rotation @ source.T).T + np.array([5.0, 2.0, -1.0])
    quaternions = np.tile([0.0, 0.0, 0.0, 1.0], (4, 1))
    gt = TumTrajectory(times, target, quaternions, Path("gt.tum"), True)
    est = TumTrajectory(times + 100.0, source, quaternions, Path("est.tum"), True)

    sync = Synchronizer(times + 200.0, gt, est, sync_mode="relative", alignment="se3")

    assert sync.se3_alignment is not None
    assert sync.se3_alignment.matched_pairs == 4
    np.testing.assert_allclose(sync.estimation_positions, target, atol=1e-12)
    np.testing.assert_allclose(sync.translation_errors, 0.0, atol=1e-12)


def test_pcd_uses_common_normalized_times_offset_and_origin_alignment():
    gt = trajectory([100.0, 101.0, 102.0], [0.0, 1.0, 2.0])
    pcd = trajectory([500.0, 501.0, 502.0], [10.0, 11.0, 12.0])
    sync = Synchronizer(
        np.asarray([900.0, 901.0, 902.0]),
        gt,
        None,
        sync_mode="relative",
        alignment="origin",
        pcd=pcd,
        pcd_offset=0.5,
    )
    np.testing.assert_allclose(sync.pcd_sync_times, [0.5, 1.5, 2.5])
    np.testing.assert_allclose(sync.pcd_positions, gt.positions)
    assert sync.pcd_keyframe_at(0) == -1
    assert sync.pcd_keyframe_at(1) == 0
    assert sync.pcd_keyframe_at(2) == 1
