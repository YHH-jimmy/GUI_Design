import csv
import json
import struct

import numpy as np
import pytest

from tum_bag_gui.pcd import (
    MapAccumulator,
    MapPointLimitError,
    PcdCloud,
    PcdCloudCache,
    PcdFormatError,
    PcdPlaybackError,
    load_playback_source,
    read_pcd,
)
from tum_bag_gui.tum.alignment import SE3Alignment


HEADER = (
    "# .PCD v0.7\n"
    "VERSION 0.7\n"
    "FIELDS x y z intensity\n"
    "SIZE 4 4 4 4\n"
    "TYPE F F F F\n"
    "COUNT 1 1 1 1\n"
    "WIDTH {count}\n"
    "HEIGHT 1\n"
    "POINTS {count}\n"
    "DATA {encoding}\n"
)


def write_pcd(path, points, encoding="binary"):
    values = np.asarray(points, dtype=np.float32)
    header = HEADER.format(count=len(values), encoding=encoding).encode()
    if encoding == "binary":
        path.write_bytes(header + values.astype("<f4").tobytes())
    elif encoding == "ascii":
        rows = "\n".join(" ".join(str(float(value)) for value in row) for row in values)
        path.write_bytes(header + (rows + ("\n" if rows else "")).encode())
    else:
        path.write_bytes(header)


def make_playback(tmp_path, frames=2, points_per_layer=2):
    root = tmp_path / "playback"
    keyframes = root / "keyframes"
    keyframes.mkdir(parents=True)
    metadata = {
        "format_version": 1,
        "status": "complete",
        "timestamp_source": "lidar_header_stamp",
        "timestamp_unit": "nanoseconds",
        "point_cloud_frame": "keyframe_local",
        "pose_parent_frame": "map",
        "pose_child_frame": "lidar",
        "pose_transform": "T_map_keyframe",
        "pose_type": "final_optimized_at_export",
        "keyframe_count": frames,
    }
    (root / "metadata.json").write_text(json.dumps(metadata), encoding="utf-8")
    (root / "READY").write_text("format_version=1\n", encoding="utf-8")
    columns = [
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
    ]
    with (root / "keyframes.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        for index in range(frames):
            corner_name = f"keyframes/{index:06d}_corner.pcd"
            surf_name = f"keyframes/{index:06d}_surf.pcd"
            points = np.column_stack(
                (
                    np.arange(points_per_layer, dtype=np.float32),
                    np.zeros(points_per_layer, dtype=np.float32),
                    np.zeros(points_per_layer, dtype=np.float32),
                    np.ones(points_per_layer, dtype=np.float32),
                )
            )
            write_pcd(root / corner_name, points)
            write_pcd(root / surf_name, points)
            writer.writerow(
                {
                    "keyframe_id": index,
                    "lidar_timestamp_ns": 1_000_000_000 + index * 1_000_000_000,
                    "tx": index * 10,
                    "ty": 0,
                    "tz": 0,
                    "qx": 0,
                    "qy": 0,
                    "qz": 0,
                    "qw": 1,
                    "roll": 0,
                    "pitch": 0,
                    "yaw": 0,
                    "corner_file": corner_name,
                    "surf_file": surf_name,
                    "corner_points": points_per_layer,
                    "surf_points": points_per_layer,
                }
            )
    return root


@pytest.mark.parametrize("encoding", ["ascii", "binary"])
def test_reads_ascii_and_binary_xyz_intensity(tmp_path, encoding):
    path = tmp_path / "cloud.pcd"
    expected = np.asarray([[1, 2, 3, 4], [5, 6, 7, 8]], dtype=np.float32)
    write_pcd(path, expected, encoding)
    cloud = read_pcd(path)
    np.testing.assert_allclose(cloud.positions, expected[:, :3])
    np.testing.assert_allclose(cloud.intensity, expected[:, 3])


def test_rejects_truncated_nonfinite_and_compressed_pcd(tmp_path):
    truncated = tmp_path / "truncated.pcd"
    write_pcd(truncated, [[1, 2, 3, 4]])
    truncated.write_bytes(truncated.read_bytes()[:-2])
    with pytest.raises(PcdFormatError, match="payload size"):
        read_pcd(truncated)

    nonfinite = tmp_path / "nonfinite.pcd"
    write_pcd(nonfinite, [[np.nan, 2, 3, 4]])
    with pytest.raises(PcdFormatError, match="finite"):
        read_pcd(nonfinite)

    compressed = tmp_path / "compressed.pcd"
    write_pcd(compressed, [], "binary_compressed")
    with pytest.raises(PcdFormatError, match="not supported"):
        read_pcd(compressed)


def test_reader_rejects_payload_above_memory_limit(tmp_path):
    path = tmp_path / "large_for_limit.pcd"
    write_pcd(path, [[1, 2, 3, 4]], "ascii")

    with pytest.raises(PcdFormatError, match="PCD cache limit"):
        read_pcd(path, max_bytes=8)


def test_loads_and_validates_playback_source(tmp_path):
    root = make_playback(tmp_path)
    source = load_playback_source(root.parent)
    assert len(source.records) == 2
    assert source.total_points == 8
    np.testing.assert_allclose(source.timestamps, [1.0, 2.0])
    np.testing.assert_allclose(source.positions[:, 0], [0.0, 10.0])
    assert len(source.as_trajectory()) == 2


def test_playback_rejects_missing_ready_path_escape_and_count_mismatch(tmp_path):
    root = make_playback(tmp_path)
    (root / "READY").unlink()
    with pytest.raises(PcdPlaybackError, match="READY"):
        load_playback_source(root)

    root = make_playback(tmp_path / "escape")
    csv_path = root / "keyframes.csv"
    text = csv_path.read_text(encoding="utf-8").replace(
        "keyframes/000000_corner.pcd", "../outside.pcd"
    )
    csv_path.write_text(text, encoding="utf-8")
    with pytest.raises(PcdPlaybackError, match="relative path"):
        load_playback_source(root)

    root = make_playback(tmp_path / "count")
    csv_path = root / "keyframes.csv"
    text = csv_path.read_text(encoding="utf-8").replace(",2,2\n", ",3,2\n", 1)
    csv_path.write_text(text, encoding="utf-8")
    with pytest.raises(PcdPlaybackError, match="point count"):
        load_playback_source(root)


def test_pcd_cache_is_byte_limited_lru():
    cache = PcdCloudCache(max_bytes=48)
    cloud = PcdCloud(np.zeros((2, 3), dtype=np.float32), None)
    assert cloud.nbytes == 24
    assert cache.put((0, "corner"), cloud)
    assert cache.put((1, "corner"), cloud)
    assert cache.get((0, "corner")) is cloud
    assert cache.put((2, "corner"), cloud)
    assert cache.get((1, "corner")) is None
    assert cache.total_bytes <= 48


def test_map_accumulator_transforms_aligns_seeks_and_limits_points(tmp_path):
    source = load_playback_source(make_playback(tmp_path, frames=2, points_per_layer=2))
    cache = PcdCloudCache(1024 * 1024)
    alignment = SE3Alignment(np.eye(3), np.asarray([0, 5, 0]), 2)
    accumulator = MapAccumulator(source, cache, alignment=alignment)
    snapshot = accumulator.seek(1)
    assert snapshot.raw_point_count == 8
    np.testing.assert_allclose(snapshot.corner[:2, 1], [5, 5])
    np.testing.assert_allclose(snapshot.corner[2:, 0], [10, 11])
    np.testing.assert_allclose(snapshot.trajectory[:, :2], [[0, 5], [10, 5]])

    first = accumulator.seek(0)
    assert first.keyframe_index == 0
    assert first.raw_point_count == 4
    np.testing.assert_allclose(first.corner[:, 0], [0, 1])

    full = MapAccumulator(source, cache, quality="full", max_points=3)
    with pytest.raises(MapPointLimitError):
        full.seek(0)

    auto = MapAccumulator(source, cache, quality="auto", max_points=3)
    limited = auto.seek(1)
    assert len(limited.corner) + len(limited.surf) <= 3
    assert limited.voxel_size > 0


def test_map_accumulator_profiles_each_new_keyframe_only(tmp_path):
    source = load_playback_source(make_playback(tmp_path, frames=3))
    measured = []

    def measure(function):
        measured.append(len(measured))
        function()

    accumulator = MapAccumulator(
        source,
        PcdCloudCache(1024 * 1024),
        measure_keyframe=measure,
    )
    accumulator.seek(1)
    accumulator.seek(2)
    accumulator.seek(2)
    assert measured == [0, 1, 2]
