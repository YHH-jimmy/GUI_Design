from dataclasses import dataclass
from typing import Mapping

import numpy as np

from tum_bag_gui.tum.alignment import SE3Alignment, align_positions_origin, apply_se3, estimate_se3_umeyama
from tum_bag_gui.tum.association import AssociationResult, nearest_indices
from tum_bag_gui.tum.trajectory import TumTrajectory

from .error_metrics import ErrorStatistics, compute_error_statistics


SYNC_MODES = {"auto", "absolute", "relative"}
ALIGNMENT_MODES = {"none", "origin", "se3"}


def resolve_sync_mode(requested_mode: str, sources: Mapping[str, np.ndarray]) -> str:
    if requested_mode not in SYNC_MODES:
        raise ValueError(f"Unsupported sync mode: {requested_mode}")
    if requested_mode != "auto":
        return requested_mode
    nonempty = [np.asarray(values, dtype=np.float64) for values in sources.values() if len(values)]
    if len(nonempty) <= 1:
        return "absolute"
    latest_start = max(float(np.min(values)) for values in nonempty)
    earliest_end = min(float(np.max(values)) for values in nonempty)
    return "absolute" if latest_start <= earliest_end else "relative"


def normalize_timestamps(timestamps: np.ndarray, mode: str) -> np.ndarray:
    values = np.asarray(timestamps, dtype=np.float64)
    if values.size == 0:
        return values.copy()
    if mode == "absolute":
        return values.copy()
    if mode == "relative":
        return values - values[0]
    raise ValueError(f"Normalization requires resolved mode, got: {mode}")


@dataclass(frozen=True)
class FrameSyncResult:
    image_sync_time: float
    gt: AssociationResult
    estimation: AssociationResult
    error_vector: np.ndarray | None
    translation_error: float | None


class Synchronizer:
    """Precomputes associations using only normalized, offset-adjusted times."""

    def __init__(
        self,
        image_timestamps: np.ndarray,
        gt: TumTrajectory | None,
        estimation: TumTrajectory | None,
        sync_mode: str = "auto",
        alignment: str = "none",
        max_time_diff: float = 0.05,
        gt_offset: float = 0.0,
        estimation_offset: float = 0.0,
        image_offset: float = 0.0,
        pcd: TumTrajectory | None = None,
        pcd_offset: float = 0.0,
    ):
        if max_time_diff < 0:
            raise ValueError("max_time_diff must be non-negative")
        if alignment not in ALIGNMENT_MODES:
            raise ValueError(f"Unsupported alignment mode: {alignment}")
        self.gt = gt
        self.estimation = estimation
        self.pcd = pcd
        self.max_time_diff = float(max_time_diff)
        self.alignment = alignment
        raw_image = np.asarray(image_timestamps, dtype=np.float64)
        source_times: dict[str, np.ndarray] = {"image": raw_image}
        if gt is not None:
            source_times["gt"] = gt.timestamps
        if estimation is not None:
            source_times["estimation"] = estimation.timestamps
        if pcd is not None:
            source_times["pcd"] = pcd.timestamps
        self.resolved_mode = resolve_sync_mode(sync_mode, source_times)
        self.requested_mode = sync_mode

        self.image_sync_times = normalize_timestamps(raw_image, self.resolved_mode) + image_offset
        self.gt_sync_times = (
            normalize_timestamps(gt.timestamps, self.resolved_mode) + gt_offset
            if gt is not None
            else np.empty(0, dtype=np.float64)
        )
        self.estimation_sync_times = (
            normalize_timestamps(estimation.timestamps, self.resolved_mode) + estimation_offset
            if estimation is not None
            else np.empty(0, dtype=np.float64)
        )
        self.pcd_sync_times = (
            normalize_timestamps(pcd.timestamps, self.resolved_mode) + pcd_offset
            if pcd is not None
            else np.empty(0, dtype=np.float64)
        )
        self.se3_alignment: SE3Alignment | None = None
        self.pcd_se3_alignment: SE3Alignment | None = None
        self.pcd_alignment: SE3Alignment | None = None
        self.estimation_positions = self._aligned_estimation_positions()
        self.pcd_positions = self._aligned_pcd_positions()
        self._precompute()

    def _aligned_estimation_positions(self) -> np.ndarray:
        if self.estimation is None:
            return np.empty((0, 3), dtype=np.float64)
        if self.alignment == "origin" and self.gt is not None:
            return align_positions_origin(self.gt.positions, self.estimation.positions)
        if self.alignment == "se3" and self.gt is not None:
            gt_indices, differences = nearest_indices(self.gt_sync_times, self.estimation_sync_times)
            matched = (gt_indices >= 0) & (np.abs(differences) <= self.max_time_diff)
            source = self.estimation.positions[matched]
            target = self.gt.positions[gt_indices[matched]]
            self.se3_alignment = estimate_se3_umeyama(source, target)
            return apply_se3(self.estimation.positions, self.se3_alignment)
        return self.estimation.positions.copy()

    def _aligned_pcd_positions(self) -> np.ndarray:
        if self.pcd is None:
            return np.empty((0, 3), dtype=np.float64)
        if self.alignment == "origin" and self.gt is not None:
            translation = self.gt.positions[0] - self.pcd.positions[0]
            self.pcd_alignment = SE3Alignment(np.eye(3), translation, 1)
            return apply_se3(self.pcd.positions, self.pcd_alignment)
        if self.alignment == "se3" and self.gt is not None:
            gt_indices, differences = nearest_indices(
                self.gt_sync_times, self.pcd_sync_times
            )
            matched = (gt_indices >= 0) & (
                np.abs(differences) <= self.max_time_diff
            )
            source = self.pcd.positions[matched]
            target = self.gt.positions[gt_indices[matched]]
            self.pcd_se3_alignment = estimate_se3_umeyama(source, target)
            self.pcd_alignment = self.pcd_se3_alignment
            return apply_se3(self.pcd.positions, self.pcd_se3_alignment)
        return self.pcd.positions.copy()

    def pcd_keyframe_at(self, frame_index: int) -> int:
        if frame_index < 0 or frame_index >= len(self.image_sync_times):
            raise IndexError(f"Frame index out of range: {frame_index}")
        if len(self.pcd_sync_times) == 0:
            return -1
        return int(
            np.searchsorted(
                self.pcd_sync_times,
                self.image_sync_times[frame_index],
                side="right",
            )
            - 1
        )

    def _precompute(self) -> None:
        count = len(self.image_sync_times)
        self.gt_indices, self.gt_differences = nearest_indices(self.gt_sync_times, self.image_sync_times)
        self.estimation_indices, self.estimation_differences = nearest_indices(
            self.estimation_sync_times, self.image_sync_times
        )
        self.gt_matched = (self.gt_indices >= 0) & (np.abs(self.gt_differences) <= self.max_time_diff)
        self.estimation_matched = (self.estimation_indices >= 0) & (
            np.abs(self.estimation_differences) <= self.max_time_diff
        )
        self.both_matched = self.gt_matched & self.estimation_matched
        self.error_vectors = np.full((count, 3), np.nan, dtype=np.float64)
        self.translation_errors = np.full(count, np.nan, dtype=np.float64)
        if self.gt is not None and self.estimation is not None and np.any(self.both_matched):
            mask = self.both_matched
            gt_positions = self.gt.positions[self.gt_indices[mask]]
            est_positions = self.estimation_positions[self.estimation_indices[mask]]
            vectors = est_positions - gt_positions
            self.error_vectors[mask] = vectors
            self.translation_errors[mask] = np.linalg.norm(vectors, axis=1)

    @staticmethod
    def _result(
        matched: bool,
        index: int,
        times: np.ndarray,
        differences: np.ndarray,
        frame_index: int,
        positions: np.ndarray,
        quaternions: np.ndarray,
    ) -> AssociationResult:
        if not matched:
            return AssociationResult(False, None, None, None, None, None)
        return AssociationResult(
            True,
            index,
            float(times[index]),
            float(differences[frame_index]),
            positions[index].copy(),
            quaternions[index].copy(),
        )

    def frame_result(self, frame_index: int) -> FrameSyncResult:
        if frame_index < 0 or frame_index >= len(self.image_sync_times):
            raise IndexError(f"Frame index out of range: {frame_index}")
        gt_result = (
            self._result(
                bool(self.gt_matched[frame_index]),
                int(self.gt_indices[frame_index]),
                self.gt_sync_times,
                self.gt_differences,
                frame_index,
                self.gt.positions,
                self.gt.quaternions,
            )
            if self.gt is not None
            else AssociationResult(False, None, None, None, None, None)
        )
        est_result = (
            self._result(
                bool(self.estimation_matched[frame_index]),
                int(self.estimation_indices[frame_index]),
                self.estimation_sync_times,
                self.estimation_differences,
                frame_index,
                self.estimation_positions,
                self.estimation.quaternions,
            )
            if self.estimation is not None
            else AssociationResult(False, None, None, None, None, None)
        )
        error = None if not self.both_matched[frame_index] else self.error_vectors[frame_index].copy()
        magnitude = None if not self.both_matched[frame_index] else float(self.translation_errors[frame_index])
        return FrameSyncResult(float(self.image_sync_times[frame_index]), gt_result, est_result, error, magnitude)

    def histories(self, frame_index: int) -> tuple[np.ndarray, np.ndarray]:
        stop = frame_index + 1
        gt_history = np.empty((0, 3), dtype=np.float64)
        est_history = np.empty((0, 3), dtype=np.float64)
        if self.gt is not None:
            mask = self.gt_matched[:stop]
            gt_history = self.gt.positions[self.gt_indices[:stop][mask]]
        if self.estimation is not None:
            mask = self.estimation_matched[:stop]
            est_history = self.estimation_positions[self.estimation_indices[:stop][mask]]
        return gt_history, est_history

    def statistics_up_to(self, frame_index: int) -> ErrorStatistics:
        return compute_error_statistics(self.translation_errors[: frame_index + 1])
