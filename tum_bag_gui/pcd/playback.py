import csv
import json
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from typing import Callable

import numpy as np

from tum_bag_gui.tum.alignment import SE3Alignment
from tum_bag_gui.tum.trajectory import TumTrajectory

from .cache import PcdCloudCache
from .reader import PcdCloud, PcdFormatError, read_pcd, read_pcd_header


class PcdPlaybackError(ValueError):
    pass


class MapPointLimitError(PcdPlaybackError):
    pass


@dataclass(frozen=True)
class PcdPlaybackMetadata:
    root: Path
    format_version: int
    timestamp_source: str
    timestamp_unit: str
    point_cloud_frame: str
    pose_parent_frame: str
    pose_child_frame: str
    pose_transform: str
    pose_type: str
    keyframe_count: int


@dataclass(frozen=True)
class PcdKeyframeRecord:
    keyframe_id: int
    timestamp_ns: int
    translation: np.ndarray
    quaternion: np.ndarray
    rpy: np.ndarray
    corner_path: Path
    surf_path: Path
    corner_points: int
    surf_points: int

    @property
    def timestamp(self) -> float:
        return self.timestamp_ns * 1e-9


@dataclass(frozen=True)
class PcdPlaybackSource:
    metadata: PcdPlaybackMetadata
    records: tuple[PcdKeyframeRecord, ...]

    @property
    def timestamps(self) -> np.ndarray:
        return np.asarray([record.timestamp for record in self.records], dtype=np.float64)

    @property
    def positions(self) -> np.ndarray:
        if not self.records:
            return np.empty((0, 3), dtype=np.float64)
        return np.vstack([record.translation for record in self.records])

    @property
    def quaternions(self) -> np.ndarray:
        if not self.records:
            return np.empty((0, 4), dtype=np.float64)
        return np.vstack([record.quaternion for record in self.records])

    @property
    def total_points(self) -> int:
        return sum(record.corner_points + record.surf_points for record in self.records)

    def as_trajectory(self) -> TumTrajectory:
        return TumTrajectory(
            timestamps=self.timestamps,
            positions=self.positions,
            quaternions=self.quaternions,
            source_path=self.metadata.root / "keyframes.csv",
            is_position_only=False,
        )


def _resolve_root(path: str | Path) -> Path:
    selected = Path(path).expanduser().resolve()
    if (selected / "metadata.json").is_file():
        return selected
    child = selected / "playback"
    if (child / "metadata.json").is_file():
        return child
    raise PcdPlaybackError(
        f"Selected directory contains neither metadata.json nor playback/metadata.json: {selected}"
    )


def _required_string(data: dict, key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value:
        raise PcdPlaybackError(f"metadata.json field '{key}' must be a non-empty string")
    return value


def _safe_relative(root: Path, value: str, label: str) -> Path:
    candidate = Path(value)
    if candidate.is_absolute() or ".." in candidate.parts:
        raise PcdPlaybackError(f"{label} must be a relative path inside playback/")
    resolved = (root / candidate).resolve()
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise PcdPlaybackError(f"{label} escapes the playback directory") from exc
    if not resolved.is_file():
        raise PcdPlaybackError(f"{label} does not exist: {resolved}")
    return resolved


def _float(row: dict[str, str], key: str, row_number: int) -> float:
    try:
        value = float(row[key])
    except (KeyError, TypeError, ValueError) as exc:
        raise PcdPlaybackError(f"CSV row {row_number}: invalid {key}") from exc
    if not np.isfinite(value):
        raise PcdPlaybackError(f"CSV row {row_number}: {key} must be finite")
    return value


def _int(row: dict[str, str], key: str, row_number: int) -> int:
    try:
        return int(row[key])
    except (KeyError, TypeError, ValueError) as exc:
        raise PcdPlaybackError(f"CSV row {row_number}: invalid {key}") from exc


def load_playback_source(
    path: str | Path,
    progress_callback: Callable[[int, int, int], None] | None = None,
    cancel_callback: Callable[[], bool] | None = None,
) -> PcdPlaybackSource:
    root = _resolve_root(path)
    if not (root / "READY").is_file():
        raise PcdPlaybackError(f"Playback READY marker is missing: {root}")
    try:
        metadata_data = json.loads((root / "metadata.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PcdPlaybackError(f"Unable to read metadata.json: {exc}") from exc
    if not isinstance(metadata_data, dict):
        raise PcdPlaybackError("metadata.json must contain a JSON object")
    if metadata_data.get("format_version") != 1:
        raise PcdPlaybackError("Only playback format_version 1 is supported")
    if metadata_data.get("status") != "complete":
        raise PcdPlaybackError("metadata.json status must be 'complete'")
    try:
        keyframe_count = int(metadata_data["keyframe_count"])
    except (KeyError, TypeError, ValueError) as exc:
        raise PcdPlaybackError("metadata.json keyframe_count must be an integer") from exc
    if keyframe_count < 0:
        raise PcdPlaybackError("metadata.json keyframe_count must be non-negative")
    metadata = PcdPlaybackMetadata(
        root=root,
        format_version=1,
        timestamp_source=_required_string(metadata_data, "timestamp_source"),
        timestamp_unit=_required_string(metadata_data, "timestamp_unit"),
        point_cloud_frame=_required_string(metadata_data, "point_cloud_frame"),
        pose_parent_frame=_required_string(metadata_data, "pose_parent_frame"),
        pose_child_frame=_required_string(metadata_data, "pose_child_frame"),
        pose_transform=_required_string(metadata_data, "pose_transform"),
        pose_type=_required_string(metadata_data, "pose_type"),
        keyframe_count=keyframe_count,
    )
    if metadata.timestamp_source != "lidar_header_stamp":
        raise PcdPlaybackError("timestamp_source must be lidar_header_stamp")
    if metadata.timestamp_unit != "nanoseconds":
        raise PcdPlaybackError("timestamp_unit must be nanoseconds")
    if metadata.pose_transform != "T_map_keyframe":
        raise PcdPlaybackError("pose_transform must be T_map_keyframe")

    csv_path = root / "keyframes.csv"
    required_columns = {
        "keyframe_id",
        "lidar_timestamp_ns",
        "tx",
        "ty",
        "tz",
        "qx",
        "qy",
        "qz",
        "qw",
        "roll",
        "pitch",
        "yaw",
        "corner_file",
        "surf_file",
        "corner_points",
        "surf_points",
    }
    try:
        with csv_path.open("r", encoding="utf-8", newline="") as stream:
            reader = csv.DictReader(stream)
            if reader.fieldnames is None or set(reader.fieldnames) != required_columns:
                raise PcdPlaybackError(
                    "keyframes.csv columns do not match playback format version 1"
                )
            rows = list(reader)
    except OSError as exc:
        raise PcdPlaybackError(f"Unable to read keyframes.csv: {exc}") from exc
    if len(rows) != keyframe_count:
        raise PcdPlaybackError(
            f"keyframes.csv has {len(rows)} rows; metadata declares {keyframe_count}"
        )

    records: list[PcdKeyframeRecord] = []
    previous_timestamp: int | None = None
    cumulative_points = 0
    for expected_id, row in enumerate(rows):
        if cancel_callback is not None and cancel_callback():
            raise InterruptedError("PCD playback loading was cancelled")
        row_number = expected_id + 2
        keyframe_id = _int(row, "keyframe_id", row_number)
        timestamp_ns = _int(row, "lidar_timestamp_ns", row_number)
        if keyframe_id != expected_id:
            raise PcdPlaybackError(
                f"CSV row {row_number}: expected keyframe_id {expected_id}, got {keyframe_id}"
            )
        if previous_timestamp is not None and timestamp_ns < previous_timestamp:
            raise PcdPlaybackError("keyframe timestamps must be non-decreasing")
        previous_timestamp = timestamp_ns
        translation = np.asarray(
            [_float(row, key, row_number) for key in ("tx", "ty", "tz")],
            dtype=np.float64,
        )
        quaternion = np.asarray(
            [_float(row, key, row_number) for key in ("qx", "qy", "qz", "qw")],
            dtype=np.float64,
        )
        norm = float(np.linalg.norm(quaternion))
        if norm <= np.finfo(np.float64).eps:
            raise PcdPlaybackError(f"CSV row {row_number}: quaternion has zero norm")
        quaternion /= norm
        rpy = np.asarray(
            [_float(row, key, row_number) for key in ("roll", "pitch", "yaw")],
            dtype=np.float64,
        )
        corner_path = _safe_relative(root, row["corner_file"], "corner_file")
        surf_path = _safe_relative(root, row["surf_file"], "surf_file")
        corner_points = _int(row, "corner_points", row_number)
        surf_points = _int(row, "surf_points", row_number)
        if corner_points < 0 or surf_points < 0:
            raise PcdPlaybackError(f"CSV row {row_number}: point counts must be non-negative")
        try:
            actual_corner = read_pcd_header(corner_path).points
            actual_surf = read_pcd_header(surf_path).points
        except PcdFormatError as exc:
            raise PcdPlaybackError(str(exc)) from exc
        if actual_corner != corner_points or actual_surf != surf_points:
            raise PcdPlaybackError(
                f"CSV row {row_number}: PCD point count does not match CSV"
            )
        records.append(
            PcdKeyframeRecord(
                keyframe_id,
                timestamp_ns,
                translation,
                quaternion,
                rpy,
                corner_path,
                surf_path,
                corner_points,
                surf_points,
            )
        )
        cumulative_points += corner_points + surf_points
        if progress_callback is not None:
            progress_callback(expected_id + 1, keyframe_count, cumulative_points)
    return PcdPlaybackSource(metadata, tuple(records))


def quaternion_rotation_matrix(quaternion: np.ndarray) -> np.ndarray:
    x, y, z, w = np.asarray(quaternion, dtype=np.float64)
    return np.asarray(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ],
        dtype=np.float64,
    )


def transform_positions(
    positions: np.ndarray,
    record: PcdKeyframeRecord,
    alignment: SE3Alignment | None,
) -> np.ndarray:
    rotation = quaternion_rotation_matrix(record.quaternion)
    transformed = (rotation @ np.asarray(positions, dtype=np.float64).T).T
    transformed += record.translation
    if alignment is not None:
        transformed = (alignment.rotation @ transformed.T).T + alignment.translation
    return np.ascontiguousarray(transformed, dtype=np.float32)


def voxel_downsample(points: np.ndarray, leaf_size: float) -> np.ndarray:
    values = np.asarray(points, dtype=np.float32)
    if len(values) == 0 or leaf_size <= 0:
        return np.ascontiguousarray(values)
    keys = np.floor(values.astype(np.float64) / leaf_size).astype(np.int64)
    _, indices = np.unique(keys, axis=0, return_index=True)
    return np.ascontiguousarray(values[np.sort(indices)], dtype=np.float32)


@dataclass(frozen=True)
class MapSnapshot:
    corner: np.ndarray
    surf: np.ndarray
    trajectory: np.ndarray
    keyframe_index: int
    raw_point_count: int
    voxel_size: float


class MapAccumulator:
    QUALITY_VOXELS = {
        "full": 0.0,
        "voxel-0.1": 0.1,
        "voxel-0.2": 0.2,
        "voxel-0.5": 0.5,
    }

    def __init__(
        self,
        source: PcdPlaybackSource,
        cache: PcdCloudCache,
        quality: str = "auto",
        max_points: int = 2_000_000,
        alignment: SE3Alignment | None = None,
        measure_keyframe: Callable[[Callable[[], None]], None] | None = None,
    ):
        if quality not in {"auto", *self.QUALITY_VOXELS}:
            raise ValueError(f"Unsupported map quality: {quality}")
        if max_points <= 0:
            raise ValueError("max_points must be positive")
        self.source = source
        self.cache = cache
        self.quality = quality
        self.max_points = int(max_points)
        self.alignment = alignment
        self.measure_keyframe = measure_keyframe
        self._corner_parts: list[np.ndarray] = []
        self._surf_parts: list[np.ndarray] = []
        self._current_index = -1
        self._raw_point_count = 0
        self._voxel_size = self._initial_voxel()
        self._lock = Lock()

    @property
    def current_index(self) -> int:
        with self._lock:
            return self._current_index

    def _initial_voxel(self) -> float:
        if self.quality == "auto":
            return 0.0 if self.source.total_points <= self.max_points else 0.1
        return self.QUALITY_VOXELS[self.quality]

    def clear(self) -> None:
        with self._lock:
            self._corner_parts.clear()
            self._surf_parts.clear()
            self._current_index = -1
            self._raw_point_count = 0
            self._voxel_size = self._initial_voxel()

    def _load(self, index: int, layer: str) -> PcdCloud:
        key = (index, layer)
        cached = self.cache.get(key)
        if cached is not None:
            return cached
        record = self.source.records[index]
        cloud = read_pcd(
            record.corner_path if layer == "corner" else record.surf_path,
            max_bytes=self.cache.max_bytes,
        )
        self.cache.put(key, cloud)
        return cloud

    def _compact(self, force_limit: bool = False) -> None:
        corner = (
            np.concatenate(self._corner_parts)
            if self._corner_parts
            else np.empty((0, 3), dtype=np.float32)
        )
        surf = (
            np.concatenate(self._surf_parts)
            if self._surf_parts
            else np.empty((0, 3), dtype=np.float32)
        )
        while force_limit and len(corner) + len(surf) > self.max_points:
            if self.quality == "full":
                raise MapPointLimitError(
                    f"Full map has {len(corner) + len(surf)} points, above "
                    f"the {self.max_points} point safety limit"
                )
            choices = (0.1, 0.2, 0.5, 1.0)
            larger = [value for value in choices if value > self._voxel_size]
            self._voxel_size = larger[0] if larger else max(2.0, self._voxel_size * 2.0)
            corner = voxel_downsample(corner, self._voxel_size)
            surf = voxel_downsample(surf, self._voxel_size)
        self._corner_parts = [corner] if len(corner) else []
        self._surf_parts = [surf] if len(surf) else []

    def _append_keyframe(self, index: int) -> None:
        record = self.source.records[index]
        corner = self._load(index, "corner")
        surf = self._load(index, "surf")
        corner_points = transform_positions(
            corner.positions, record, self.alignment
        )
        surf_points = transform_positions(surf.positions, record, self.alignment)
        if self._voxel_size > 0:
            corner_points = voxel_downsample(corner_points, self._voxel_size)
            surf_points = voxel_downsample(surf_points, self._voxel_size)
        self._corner_parts.append(corner_points)
        self._surf_parts.append(surf_points)
        self._raw_point_count += len(corner) + len(surf)
        self._current_index = index

    def seek(
        self,
        target_index: int,
        cancelled: Callable[[], bool] | None = None,
        progress: Callable[[int, int, int], None] | None = None,
    ) -> MapSnapshot:
        if target_index < -1 or target_index >= len(self.source.records):
            raise IndexError(f"PCD keyframe index out of range: {target_index}")
        with self._lock:
            if target_index < self._current_index:
                self._corner_parts.clear()
                self._surf_parts.clear()
                self._current_index = -1
                self._raw_point_count = 0
                self._voxel_size = self._initial_voxel()
            total = target_index + 1
            for index in range(self._current_index + 1, target_index + 1):
                if cancelled is not None and cancelled():
                    raise InterruptedError("PCD map rebuild cancelled")
                if self.measure_keyframe is None:
                    self._append_keyframe(index)
                else:
                    self.measure_keyframe(
                        lambda index=index: self._append_keyframe(index)
                    )
                displayed = sum(len(part) for part in self._corner_parts + self._surf_parts)
                if displayed > self.max_points * 2:
                    self._compact(force_limit=True)
                if progress is not None:
                    progress(index + 1, total, self._raw_point_count)
            self._compact(force_limit=True)
            corner = (
                self._corner_parts[0].copy()
                if self._corner_parts
                else np.empty((0, 3), dtype=np.float32)
            )
            surf = (
                self._surf_parts[0].copy()
                if self._surf_parts
                else np.empty((0, 3), dtype=np.float32)
            )
            trajectory = self.source.positions[: target_index + 1]
            if self.alignment is not None and len(trajectory):
                trajectory = (
                    self.alignment.rotation @ trajectory.T
                ).T + self.alignment.translation
            return MapSnapshot(
                corner,
                surf,
                np.ascontiguousarray(trajectory, dtype=np.float32),
                target_index,
                self._raw_point_count,
                self._voxel_size,
            )
