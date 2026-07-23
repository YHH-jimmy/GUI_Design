from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class AssociationResult:
    matched: bool
    index: int | None
    timestamp: float | None
    time_difference: float | None
    position: np.ndarray | None
    quaternion: np.ndarray | None


def nearest_indices(timestamps: np.ndarray, targets: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    timestamps = np.asarray(timestamps, dtype=np.float64)
    targets = np.asarray(targets, dtype=np.float64)
    if timestamps.size == 0:
        return np.full(targets.shape, -1, dtype=np.int64), np.full(targets.shape, np.inf)
    right = np.searchsorted(timestamps, targets, side="left")
    right_clipped = np.clip(right, 0, len(timestamps) - 1)
    left_clipped = np.clip(right - 1, 0, len(timestamps) - 1)
    right_diff = np.abs(timestamps[right_clipped] - targets)
    left_diff = np.abs(timestamps[left_clipped] - targets)
    choose_left = left_diff <= right_diff
    indices = np.where(choose_left, left_clipped, right_clipped).astype(np.int64)
    differences = timestamps[indices] - targets
    return indices, differences


def associate_nearest(
    timestamps: np.ndarray,
    positions: np.ndarray,
    quaternions: np.ndarray,
    target_timestamp: float,
    max_time_diff: float = 0.05,
) -> AssociationResult:
    indices, differences = nearest_indices(timestamps, np.asarray([target_timestamp], dtype=np.float64))
    index = int(indices[0])
    if index < 0 or abs(float(differences[0])) > max_time_diff:
        return AssociationResult(False, None, None, None, None, None)
    return AssociationResult(
        matched=True,
        index=index,
        timestamp=float(timestamps[index]),
        time_difference=float(differences[0]),
        position=np.asarray(positions[index], dtype=np.float64).copy(),
        quaternion=np.asarray(quaternions[index], dtype=np.float64).copy(),
    )
