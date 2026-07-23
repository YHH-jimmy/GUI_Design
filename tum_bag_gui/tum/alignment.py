import numpy as np
from dataclasses import dataclass


class AlignmentError(ValueError):
    pass


@dataclass(frozen=True)
class SE3Alignment:
    rotation: np.ndarray
    translation: np.ndarray
    matched_pairs: int


def align_positions_origin(gt_positions: np.ndarray, estimation_positions: np.ndarray) -> np.ndarray:
    estimation_positions = np.asarray(estimation_positions, dtype=np.float64)
    if len(gt_positions) == 0 or len(estimation_positions) == 0:
        return estimation_positions.copy()
    translation = np.asarray(gt_positions[0]) - estimation_positions[0]
    return estimation_positions + translation


def estimate_se3_umeyama(source: np.ndarray, target: np.ndarray) -> SE3Alignment:
    """Estimate EVO-style Umeyama rotation and translation with fixed scale 1."""
    source = np.asarray(source, dtype=np.float64)
    target = np.asarray(target, dtype=np.float64)
    if source.shape != target.shape or source.ndim != 2 or source.shape[1] != 3:
        raise AlignmentError("SE(3) alignment requires source and target arrays with shape (N, 3)")
    if len(source) < 3:
        raise AlignmentError("SE(3) alignment requires at least 3 timestamp-associated poses")
    if not np.all(np.isfinite(source)) or not np.all(np.isfinite(target)):
        raise AlignmentError("SE(3) alignment points must be finite")

    source_mean = source.mean(axis=0)
    target_mean = target.mean(axis=0)
    source_centered = source - source_mean
    target_centered = target - target_mean
    covariance = (target_centered.T @ source_centered) / len(source)
    u, singular_values, vh = np.linalg.svd(covariance)
    if np.count_nonzero(singular_values > np.finfo(singular_values.dtype).eps) < 2:
        raise AlignmentError("Degenerate covariance rank; Umeyama SE(3) alignment is not possible")
    correction = np.eye(3)
    if np.linalg.det(u) * np.linalg.det(vh) < 0.0:
        correction[-1, -1] = -1.0
    rotation = u @ correction @ vh
    translation = target_mean - rotation @ source_mean
    return SE3Alignment(rotation, translation, len(source))


def apply_se3(positions: np.ndarray, alignment: SE3Alignment) -> np.ndarray:
    positions = np.asarray(positions, dtype=np.float64)
    return (alignment.rotation @ positions.T).T + alignment.translation
