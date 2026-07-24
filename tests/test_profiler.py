import csv
import inspect
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from tum_bag_gui.bag.bag_reader import build_frame_source, build_frame_source_profiled
from tum_bag_gui.profiling import PerformanceProfiler, duration_statistics_ms


class SequenceClock:
    def __init__(self, values):
        self.values = iter(values)

    def __call__(self):
        return next(self.values)


def fixed_now():
    return datetime(2026, 7, 17, 1, 30, 0, tzinfo=timezone.utc)


def test_duration_statistics_use_nearest_rank_and_population_std():
    durations = [value * 1_000_000 for value in range(1, 21)]
    stats = duration_statistics_ms(durations)
    assert stats["count"] == 20
    assert stats["total_ms"] == pytest.approx(210.0)
    assert stats["average_ms"] == pytest.approx(10.5)
    assert stats["median_ms"] == pytest.approx(10.5)
    assert stats["p95_ms"] == pytest.approx(19.0)
    assert stats["min_ms"] == pytest.approx(1.0)
    assert stats["max_ms"] == pytest.approx(20.0)
    assert stats["std_ms"] == pytest.approx(5.766281297335398)


def test_detailed_build_writes_json_and_numbered_frame_csv(tmp_path, capsys):
    clock = SequenceClock([0, 1_000_000, 2_000_000, 3_000_000, 5_000_000, 10_000_000])
    profiler = PerformanceProfiler("detailed", tmp_path, clock_ns=clock, now=fixed_now)

    def detailed_call(clock_ns, record_frame):
        first = clock_ns()
        record_frame(0, clock_ns() - first)
        second = clock_ns()
        record_frame(1, clock_ns() - second)
        return ["first", "second"]

    result = profiler.measure_build_frame_source(
        normal_call=lambda: pytest.fail("normal path must not run in detailed mode"),
        detailed_call=detailed_call,
        bag_path="/bags/example",
        topic="/image",
    )
    profiler.finalize()

    assert result == ["first", "second"]
    csv_path = tmp_path / "performance_20260717_013000_build_frame_index_001.csv"
    with csv_path.open(encoding="utf-8", newline="") as stream:
        assert list(csv.reader(stream)) == [
            ["frame", "time_ms"],
            ["0", "1.000000"],
            ["1", "2.000000"],
        ]
    data = json.loads((tmp_path / "performance_20260717_013000.json").read_text())
    run = data["build_frame_index_runs"][0]
    assert data["schema_version"] == 1
    assert data["profile_level"] == "detailed"
    assert run["frame_count"] == 2
    assert run["total_elapsed_ms"] == pytest.approx(10.0)
    assert run["throughput_fps"] == pytest.approx(200.0)
    assert run["frame_statistics_ms"]["p95_ms"] == pytest.approx(2.0)
    assert "Build Frame Index #001" in capsys.readouterr().out


def test_basic_build_uses_normal_path_and_does_not_write_csv(tmp_path):
    profiler = PerformanceProfiler(
        "basic",
        tmp_path,
        clock_ns=SequenceClock([0, 4_000_000]),
        now=fixed_now,
    )
    result = profiler.measure_build_frame_source(
        normal_call=lambda: [1, 2, 3, 4],
        detailed_call=lambda clock, record: pytest.fail("detailed path must not run"),
        bag_path="bag",
        topic="/image",
    )
    assert result == [1, 2, 3, 4]
    assert not list(tmp_path.glob("*.csv"))
    run = profiler.snapshot()["build_frame_index_runs"][0]
    assert run["frame_statistics_ms"]["count"] == 0
    assert run["csv_file"] is None


def test_operation_failure_is_recorded_and_reraised(tmp_path):
    profiler = PerformanceProfiler(
        "basic",
        tmp_path,
        clock_ns=SequenceClock([2_000_000, 5_000_000]),
        now=fixed_now,
    )

    def fail():
        raise RuntimeError("broken input")

    with pytest.raises(RuntimeError, match="broken input"):
        profiler.measure_call("parse_tum_file", fail)
    stats = profiler.snapshot()["operations"]["parse_tum_file"]
    assert stats["calls"] == 1
    assert stats["failures"] == 1
    assert stats["total_ms"] == pytest.approx(3.0)
    assert stats["last_error"] == "RuntimeError: broken input"


def test_session_collision_and_finalize_are_safe(tmp_path, capsys):
    first = PerformanceProfiler("basic", tmp_path, now=fixed_now)
    second = PerformanceProfiler("basic", tmp_path, now=fixed_now)
    assert first.json_path.name == "performance_20260717_013000.json"
    assert second.json_path.name == "performance_20260717_013000_02.json"
    first.finalize()
    first.finalize()
    assert capsys.readouterr().out.count("Performance Session Summary") == 1


def test_multiple_builds_write_independent_numbered_csv_files(tmp_path):
    profiler = PerformanceProfiler(
        "detailed",
        tmp_path,
        clock_ns=SequenceClock(
            [
                0,
                1_000_000,
                2_000_000,
                3_000_000,
                4_000_000,
                5_000_000,
                6_000_000,
                7_000_000,
            ]
        ),
        now=fixed_now,
    )

    def run_build(clock_ns, record_frame):
        started = clock_ns()
        record_frame(0, clock_ns() - started)
        return [1]

    for _ in range(2):
        profiler.measure_build_frame_source(
            normal_call=lambda: [],
            detailed_call=run_build,
            bag_path="bag",
            topic="/image",
        )
    assert sorted(path.name for path in tmp_path.glob("*.csv")) == [
        "performance_20260717_013000_build_frame_index_001.csv",
        "performance_20260717_013000_build_frame_index_002.csv",
    ]


def test_failed_detailed_build_keeps_partial_frame_data(tmp_path):
    profiler = PerformanceProfiler(
        "detailed",
        tmp_path,
        clock_ns=SequenceClock([0, 1_000_000, 2_000_000, 4_000_000]),
        now=fixed_now,
    )

    def fail_after_frame(clock_ns, record_frame):
        started = clock_ns()
        record_frame(0, clock_ns() - started)
        raise RuntimeError("bad frame")

    with pytest.raises(RuntimeError, match="bad frame"):
        profiler.measure_build_frame_source(
            normal_call=lambda: [],
            detailed_call=fail_after_frame,
            bag_path="bag",
            topic="/image",
        )
    run = profiler.snapshot()["build_frame_index_runs"][0]
    assert run["status"] == "error"
    assert run["frame_count"] == 1
    assert run["error"] == "RuntimeError: bad frame"
    assert (tmp_path / run["csv_file"]).is_file()


def test_operation_aggregation_is_thread_safe(tmp_path):
    profiler = PerformanceProfiler("basic", tmp_path, now=fixed_now)
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(
            pool.map(
                lambda value: profiler.measure_call("decode_image", lambda: value),
                range(100),
            )
        )
    assert results == list(range(100))
    stats = profiler.snapshot()["operations"]["decode_image"]
    assert stats["calls"] == 100
    assert stats["successes"] == 100
    assert stats["failures"] == 0


def test_normal_frame_builder_has_no_profiling_parameters():
    normal_parameters = inspect.signature(build_frame_source).parameters
    detailed_parameters = inspect.signature(build_frame_source_profiled).parameters
    assert "clock_ns" not in normal_parameters
    assert "frame_timing_callback" not in normal_parameters
    assert "clock_ns" in detailed_parameters
    assert "frame_timing_callback" in detailed_parameters


def test_importing_cli_does_not_import_profiler_package():
    command = (
        "import sys; import tum_bag_gui.main; "
        "assert 'tum_bag_gui.profiling' not in sys.modules"
    )
    subprocess.run([sys.executable, "-c", command], check=True)


def test_language_neutral_schema_is_valid_json():
    schema_path = (
        inspect.getfile(PerformanceProfiler)
    )
    project_root = __import__("pathlib").Path(schema_path).resolve().parents[2]
    schema = json.loads(
        (project_root / "config" / "performance_profile.schema.json").read_text(
            encoding="utf-8"
        )
    )
    assert schema["properties"]["schema_version"]["const"] == 1
    assert "build_frame_index_runs" in schema["required"]
    assert {
        "load_pcd_playback",
        "pcd_keyframe_transform",
        "map_rebuild",
    }.issubset(schema["properties"]["operations"]["required"])
