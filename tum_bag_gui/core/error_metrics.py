from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class ErrorStatistics:
    matched_poses: int
    mean: float | None
    rmse: float | None
    maximum: float | None


def translation_error(gt_position: np.ndarray, estimation_position: np.ndarray) -> tuple[np.ndarray, float]:
    vector = np.asarray(estimation_position, dtype=np.float64) - np.asarray(gt_position, dtype=np.float64)
    return vector, float(np.linalg.norm(vector))


def compute_error_statistics(errors: np.ndarray) -> ErrorStatistics:
    values = np.asarray(errors, dtype=np.float64)
    values = values[np.isfinite(values)]
    if values.size == 0:
        return ErrorStatistics(0, None, None, None)
    return ErrorStatistics(
        matched_poses=int(values.size),
        mean=float(np.mean(values)),
        rmse=float(np.sqrt(np.mean(np.square(values)))),
        maximum=float(np.max(values)),
    )
