import csv
import json
import math
import os
import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from statistics import fmean, median, pstdev
from typing import Any, Callable, TypeVar


T = TypeVar("T")
PROFILE_LEVELS = {"basic", "detailed"}
OPERATION_NAMES = (
    "scan_image_topics",
    "build_frame_source",
    "decode_image",
    "parse_tum_file",
    "synchronizer_construction",
    "load_pcd_playback",
    "pcd_keyframe_transform",
    "map_rebuild",
)


def duration_statistics_ms(durations_ns: list[int] | tuple[int, ...]) -> dict[str, int | float | None]:
    values = [int(value) / 1_000_000.0 for value in durations_ns]
    if not values:
        return {
            "count": 0,
            "total_ms": 0.0,
            "average_ms": None,
            "median_ms": None,
            "p95_ms": None,
            "min_ms": None,
            "max_ms": None,
            "std_ms": None,
        }
    ordered = sorted(values)
    p95_index = max(0, math.ceil(0.95 * len(ordered)) - 1)
    return {
        "count": len(values),
        "total_ms": float(sum(values)),
        "average_ms": float(fmean(values)),
        "median_ms": float(median(values)),
        "p95_ms": float(ordered[p95_index]),
        "min_ms": float(ordered[0]),
        "max_ms": float(ordered[-1]),
        "std_ms": float(pstdev(values)),
    }


@dataclass
class _OperationAccumulator:
    durations_ns: list[int] = field(default_factory=list)
    successes: int = 0
    failures: int = 0
    last_error: str | None = None

    def record(self, elapsed_ns: int, error: BaseException | None) -> None:
        self.durations_ns.append(int(elapsed_ns))
        if error is None:
            self.successes += 1
        else:
            self.failures += 1
            self.last_error = f"{type(error).__name__}: {error}"

    def to_dict(self) -> dict[str, Any]:
        result = duration_statistics_ms(self.durations_ns)
        result.update(
            {
                "calls": len(self.durations_ns),
                "successes": self.successes,
                "failures": self.failures,
                "last_error": self.last_error,
            }
        )
        result.pop("count", None)
        return result


class PerformanceProfiler:
    """Thread-safe, Qt/ROS-independent performance profiling session."""

    schema_version = 1

    def __init__(
        self,
        level: str,
        output_dir: str | Path,
        clock_ns: Callable[[], int] | None = None,
        now: Callable[[], datetime] | None = None,
    ):
        if level not in PROFILE_LEVELS:
            raise ValueError(f"Unsupported profile level: {level}")
        self.level = level
        self.output_dir = Path(output_dir).expanduser()
        self._clock_ns = clock_ns or time.perf_counter_ns
        self._now = now or (lambda: datetime.now().astimezone())
        self._lock = threading.RLock()
        self._operations = {name: _OperationAccumulator() for name in OPERATION_NAMES}
        self._build_runs: list[dict[str, Any]] = []
        self._finalized = False
        self._started_at = self._now()
        self._ended_at: datetime | None = None
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.base_name, self.json_path = self._reserve_session_file()
        with self._lock:
            self._write_json_locked()

    @property
    def detailed(self) -> bool:
        return self.level == "detailed"

    def _reserve_session_file(self) -> tuple[str, Path]:
        timestamp = self._started_at.strftime("%Y%m%d_%H%M%S")
        stem = f"performance_{timestamp}"
        suffix = 1
        while True:
            candidate_stem = stem if suffix == 1 else f"{stem}_{suffix:02d}"
            candidate = self.output_dir / f"{candidate_stem}.json"
            try:
                descriptor = os.open(candidate, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
            except FileExistsError:
                suffix += 1
                continue
            os.close(descriptor)
            return candidate_stem, candidate

    def measure_call(
        self,
        operation: str,
        function: Callable[..., T],
        *args,
        **kwargs,
    ) -> T:
        if operation not in self._operations:
            raise ValueError(f"Unsupported profiled operation: {operation}")
        started_ns = self._clock_ns()
        error: BaseException | None = None
        try:
            return function(*args, **kwargs)
        except BaseException as exc:
            error = exc
            raise
        finally:
            elapsed_ns = max(0, self._clock_ns() - started_ns)
            with self._lock:
                self._operations[operation].record(elapsed_ns, error)

    def measure_build_frame_source(
        self,
        normal_call: Callable[[], T],
        detailed_call: Callable[[Callable[[], int], Callable[[int, int], None]], T],
        bag_path: str,
        topic: str,
    ) -> T:
        frame_durations: list[tuple[int, int]] = []

        def record_frame(frame_index: int, elapsed_ns: int) -> None:
            frame_durations.append((int(frame_index), max(0, int(elapsed_ns))))

        started_ns = self._clock_ns()
        error: BaseException | None = None
        result: T | None = None
        try:
            if self.detailed:
                result = detailed_call(self._clock_ns, record_frame)
            else:
                result = normal_call()
            return result
        except BaseException as exc:
            error = exc
            raise
        finally:
            elapsed_ns = max(0, self._clock_ns() - started_ns)
            frame_count = len(frame_durations)
            if result is not None:
                try:
                    frame_count = len(result)  # type: ignore[arg-type]
                except TypeError:
                    pass
            with self._lock:
                self._operations["build_frame_source"].record(elapsed_ns, error)
                run_id = len(self._build_runs) + 1
                csv_name = None
                if self.detailed:
                    csv_name = f"{self.base_name}_build_frame_index_{run_id:03d}.csv"
                    self._write_frame_csv_locked(csv_name, frame_durations)
                throughput = frame_count / (elapsed_ns / 1_000_000_000.0) if elapsed_ns else None
                run = {
                    "run_id": run_id,
                    "status": "success" if error is None else "error",
                    "bag_path": str(bag_path),
                    "topic": str(topic),
                    "frame_count": frame_count,
                    "total_elapsed_ms": elapsed_ns / 1_000_000.0,
                    "throughput_fps": throughput,
                    "frame_statistics_ms": duration_statistics_ms(
                        [duration for _, duration in frame_durations]
                    ),
                    "csv_file": csv_name,
                    "error": None if error is None else f"{type(error).__name__}: {error}",
                }
                self._build_runs.append(run)
                self._write_json_locked()
                self._print_build_report_locked(run)

    def finalize(self) -> None:
        with self._lock:
            if self._finalized:
                return
            self._finalized = True
            self._ended_at = self._now()
            self._write_json_locked()
            self._print_session_report_locked()

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return self._snapshot_locked()

    def _snapshot_locked(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "profile_level": self.level,
            "clock": "monotonic_perf_counter_ns",
            "started_at": self._started_at.isoformat(),
            "ended_at": None if self._ended_at is None else self._ended_at.isoformat(),
            "operations": {
                name: accumulator.to_dict()
                for name, accumulator in self._operations.items()
            },
            "build_frame_index_runs": list(self._build_runs),
        }

    def _write_json_locked(self) -> None:
        temporary = self.json_path.with_suffix(".json.tmp")
        try:
            temporary.write_text(
                json.dumps(self._snapshot_locked(), indent=2, ensure_ascii=True) + "\n",
                encoding="utf-8",
            )
            temporary.replace(self.json_path)
        except OSError as exc:
            print(f"Performance profiler warning: unable to write {self.json_path}: {exc}", file=sys.stderr)

    def _write_frame_csv_locked(
        self,
        filename: str,
        frame_durations: list[tuple[int, int]],
    ) -> None:
        path = self.output_dir / filename
        try:
            with path.open("x", encoding="utf-8", newline="") as stream:
                writer = csv.writer(stream, lineterminator="\n")
                writer.writerow(("frame", "time_ms"))
                for frame_index, elapsed_ns in frame_durations:
                    writer.writerow((frame_index, f"{elapsed_ns / 1_000_000.0:.6f}"))
        except OSError as exc:
            print(f"Performance profiler warning: unable to write {path}: {exc}", file=sys.stderr)

    @staticmethod
    def _format_value(value: float | None, suffix: str = "") -> str:
        return "N/A" if value is None else f"{value:.2f}{suffix}"

    def _print_build_report_locked(self, run: dict[str, Any]) -> None:
        stats = run["frame_statistics_ms"]
        print("\n========== Performance Report ==========")
        print(f"Build Frame Index #{run['run_id']:03d}")
        print()
        print(f"Frames             : {run['frame_count']}")
        print(f"Total              : {run['total_elapsed_ms'] / 1000.0:.2f} s")
        if self.detailed:
            print(f"Average            : {self._format_value(stats['average_ms'], ' ms/frame')}")
            print(f"Median             : {self._format_value(stats['median_ms'], ' ms/frame')}")
            print(f"P95                : {self._format_value(stats['p95_ms'], ' ms/frame')}")
            print(f"Min                : {self._format_value(stats['min_ms'], ' ms/frame')}")
            print(f"Max                : {self._format_value(stats['max_ms'], ' ms/frame')}")
            print(f"Std                : {self._format_value(stats['std_ms'], ' ms')}")
        print(f"Throughput         : {self._format_value(run['throughput_fps'], ' frame/s')}")
        print("========================================\n", flush=True)

    def _print_session_report_locked(self) -> None:
        print("\n========== Performance Session Summary ==========")
        print(f"{'Operation':30} {'Calls':>7} {'Total (ms)':>12} {'Avg (ms)':>10} {'Failures':>9}")
        for name in OPERATION_NAMES:
            stats = self._operations[name].to_dict()
            average = stats["average_ms"]
            average_text = "N/A" if average is None else f"{average:.3f}"
            print(
                f"{name:30} {stats['calls']:7d} {stats['total_ms']:12.3f} "
                f"{average_text:>10} {stats['failures']:9d}"
            )
        print(f"JSON: {self.json_path}")
        print("=================================================\n", flush=True)
