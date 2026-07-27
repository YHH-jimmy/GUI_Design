from __future__ import annotations

from bisect import bisect_right
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
from math import ceil
import mmap
import os
from pathlib import Path
from queue import Empty, Full, Queue
import shutil
import subprocess
import tempfile
from threading import Event, Lock, Thread
from typing import Callable


MIB = 1024 * 1024
GIB = 1024 * MIB
RECORDING_QUEUE_FRAMES = 3
VIDEO_QUALITY_PROFILES = {
    "high": {"preset": "slow", "crf": 16},
    "balanced": {"preset": "medium", "crf": 20},
    "compact": {"preset": "medium", "crf": 26},
}
CAMERA_MODES = {"fixed", "follow-estimation", "follow-gt"}


@dataclass(frozen=True)
class MemorySnapshot:
    available_bytes: int
    process_rss_bytes: int
    cgroup_limit_bytes: int | None = None
    cgroup_current_bytes: int | None = None


@dataclass(frozen=True)
class RecordingMemoryEstimate:
    width: int
    height: int
    frame_bytes: int
    queue_bytes: int
    total_bytes: int
    queue_frames: int = RECORDING_QUEUE_FRAMES


@dataclass(frozen=True)
class MemoryProbeResult:
    status: str
    message: str
    estimate: RecordingMemoryEstimate
    before: MemorySnapshot
    after: MemorySnapshot | None
    allocation_succeeded: bool


@dataclass(frozen=True)
class RecordingSettings:
    output_path: Path
    width: int
    height: int
    fps: float = 30.0
    playback_speed: float = 1.0
    range_mode: str = "full"
    show_overlay: bool = True
    quality: str = "high"
    camera_mode: str = "fixed"

    def __post_init__(self) -> None:
        if self.width <= 0 or self.height <= 0:
            raise ValueError("Recording dimensions must be positive")
        if self.width % 2 or self.height % 2:
            raise ValueError("Recording dimensions must be even")
        if not 1.0 <= self.fps <= 240.0:
            raise ValueError("Recording FPS must be between 1 and 240")
        if not 0.01 <= self.playback_speed <= 1000.0:
            raise ValueError("Playback speed must be between 0.01 and 1000")
        if self.range_mode not in {"full", "current-to-end"}:
            raise ValueError(f"Unsupported recording range: {self.range_mode}")
        if self.quality not in VIDEO_QUALITY_PROFILES:
            raise ValueError(f"Unsupported video quality: {self.quality}")
        if self.camera_mode not in CAMERA_MODES:
            raise ValueError(f"Unsupported camera mode: {self.camera_mode}")


def even_frame_size(width: int, height: int) -> tuple[int, int]:
    return max(2, int(width) // 2 * 2), max(2, int(height) // 2 * 2)


def estimate_recording_memory(
    width: int,
    height: int,
    queue_frames: int = RECORDING_QUEUE_FRAMES,
) -> RecordingMemoryEstimate:
    width, height = even_frame_size(width, height)
    if queue_frames <= 0:
        raise ValueError("queue_frames must be positive")
    frame_bytes = width * height * 4
    queue_bytes = frame_bytes * queue_frames
    capture_and_conversion = frame_bytes * 2
    ffmpeg_allowance = max(64 * MIB, frame_bytes * 4)
    return RecordingMemoryEstimate(
        width=width,
        height=height,
        frame_bytes=frame_bytes,
        queue_bytes=queue_bytes,
        total_bytes=queue_bytes + capture_and_conversion + ffmpeg_allowance,
        queue_frames=queue_frames,
    )


def recording_frame_count(
    start_time: float,
    end_time: float,
    fps: float,
    playback_speed: float,
) -> int:
    if fps <= 0.0 or playback_speed <= 0.0:
        raise ValueError("FPS and playback speed must be positive")
    duration = max(0.0, (end_time - start_time) / playback_speed)
    return max(1, ceil(duration * fps) + 1)


def recording_source_index(
    playback_times,
    start_index: int,
    end_index: int,
    output_frame: int,
    total_frames: int,
    fps: float,
    playback_speed: float,
) -> int:
    if output_frame >= total_frames - 1:
        return end_index
    start_time = float(playback_times[start_index])
    source_time = start_time + (output_frame / fps) * playback_speed
    return max(
        start_index,
        min(end_index, bisect_right(playback_times, source_time) - 1),
    )


def _read_key_kib(path: Path, key: str) -> int:
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith(f"{key}:"):
                return int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    return 0


def _read_int(path: Path) -> int | None:
    try:
        value = path.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if not value or value == "max":
        return None
    try:
        parsed = int(value)
    except ValueError:
        return None
    return parsed if parsed > 0 else None


def read_memory_snapshot() -> MemorySnapshot:
    available = _read_key_kib(Path("/proc/meminfo"), "MemAvailable")
    rss = _read_key_kib(Path("/proc/self/status"), "VmRSS")
    cgroup_limit = _read_int(Path("/sys/fs/cgroup/memory.max"))
    cgroup_current = _read_int(Path("/sys/fs/cgroup/memory.current"))
    if cgroup_limit is not None and cgroup_current is not None:
        available = min(available, max(0, cgroup_limit - cgroup_current))
    return MemorySnapshot(available, rss, cgroup_limit, cgroup_current)


def assess_recording_memory(
    estimate: RecordingMemoryEstimate,
    snapshot: MemorySnapshot,
) -> tuple[str, str]:
    reserve = max(2 * GIB, int(snapshot.available_bytes * 0.2))
    remaining = snapshot.available_bytes - estimate.total_bytes
    if snapshot.available_bytes <= 0:
        return "unsafe", "Available RAM could not be determined"
    if remaining < reserve:
        return "unsafe", "Recording would enter the required system RAM reserve"
    if remaining < reserve * 2:
        return "warning", "Allocation is possible, but remaining RAM headroom is limited"
    return "safe", "Estimated recording memory has sufficient headroom"


def probe_recording_memory(
    estimate: RecordingMemoryEstimate,
    snapshot_reader: Callable[[], MemorySnapshot] = read_memory_snapshot,
) -> MemoryProbeResult:
    before = snapshot_reader()
    status, message = assess_recording_memory(estimate, before)
    if status == "unsafe":
        return MemoryProbeResult(status, message, estimate, before, None, False)
    allocation_succeeded = False
    try:
        allocation = mmap.mmap(-1, estimate.total_bytes)
        try:
            page_size = mmap.PAGESIZE
            for offset in range(0, estimate.total_bytes, page_size):
                allocation[offset] = 0
            allocation[estimate.total_bytes - 1] = 0
            allocation_succeeded = True
        finally:
            allocation.close()
    except (BufferError, MemoryError, OSError) as exc:
        return MemoryProbeResult(
            "unsafe",
            f"RAM allocation probe failed: {exc}",
            estimate,
            before,
            snapshot_reader(),
            False,
        )
    return MemoryProbeResult(
        status,
        message,
        estimate,
        before,
        snapshot_reader(),
        allocation_succeeded,
    )


def ffmpeg_path() -> str | None:
    return shutil.which("ffmpeg")


class FfmpegVideoWriter:
    def __init__(
        self,
        settings: RecordingSettings,
        queue_frames: int = RECORDING_QUEUE_FRAMES,
        executable: str | None = None,
        popen_factory: Callable[..., subprocess.Popen] = subprocess.Popen,
    ):
        if queue_frames <= 0:
            raise ValueError("queue_frames must be positive")
        self.settings = settings
        self.queue_frames = int(queue_frames)
        self.executable = executable or ffmpeg_path()
        self._popen_factory = popen_factory
        self._queue: Queue[bytes] = Queue(maxsize=self.queue_frames)
        self._cancelled = Event()
        self._finish_requested = Event()
        self._done = Event()
        self._lock = Lock()
        self._process: subprocess.Popen | None = None
        self._thread: Thread | None = None
        self._stderr_file = None
        self.frames_written = 0
        self.error: str | None = None
        self.part_path = settings.output_path.with_suffix(
            settings.output_path.suffix + ".part"
        )

    @property
    def pending_frames(self) -> int:
        return self._queue.qsize()

    @property
    def done(self) -> bool:
        return self._done.is_set()

    @property
    def cancelled(self) -> bool:
        return self._cancelled.is_set()

    def start(self) -> None:
        if not self.executable:
            raise RuntimeError(
                "FFmpeg is not installed. Run ./install_dependencies.sh first."
            )
        self.settings.output_path.parent.mkdir(parents=True, exist_ok=True)
        quality = VIDEO_QUALITY_PROFILES[self.settings.quality]
        command = [
            self.executable,
            "-y",
            "-loglevel",
            "error",
            "-f",
            "rawvideo",
            "-pixel_format",
            "rgba",
            "-video_size",
            f"{self.settings.width}x{self.settings.height}",
            "-framerate",
            f"{self.settings.fps:g}",
            "-i",
            "-",
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            str(quality["preset"]),
            "-crf",
            str(quality["crf"]),
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            "-f",
            "mp4",
            str(self.part_path),
        ]
        self._stderr_file = tempfile.TemporaryFile()
        try:
            self._process = self._popen_factory(
                command,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=self._stderr_file,
            )
        except Exception:
            self._stderr_file.close()
            self._stderr_file = None
            raise
        self._thread = Thread(target=self._run, name="tum-bag-gui-ffmpeg", daemon=True)
        self._thread.start()

    def try_submit(self, frame: bytes) -> bool:
        if self.done or self.cancelled or self._finish_requested.is_set():
            return False
        expected = self.settings.width * self.settings.height * 4
        if len(frame) != expected:
            raise ValueError(f"RGBA frame has {len(frame)} bytes; expected {expected}")
        try:
            self._queue.put_nowait(frame)
        except Full:
            return False
        return True

    def request_finish(self) -> None:
        self._finish_requested.set()

    def cancel(self) -> None:
        self._cancelled.set()
        process = self._process
        if process is not None and process.poll() is None:
            process.terminate()

    def _run(self) -> None:
        process = self._process
        try:
            if process is None or process.stdin is None:
                raise RuntimeError("FFmpeg process was not started")
            while not self._cancelled.is_set():
                try:
                    frame = self._queue.get(timeout=0.05)
                except Empty:
                    if self._finish_requested.is_set():
                        break
                    continue
                try:
                    process.stdin.write(frame)
                    self.frames_written += 1
                finally:
                    self._queue.task_done()
            process.stdin.close()
            return_code = process.wait()
            self._stderr_file.seek(0)
            stderr = self._stderr_file.read().decode(
                "utf-8", errors="replace"
            ).strip()
            if self._cancelled.is_set():
                self.part_path.unlink(missing_ok=True)
            elif return_code != 0:
                raise RuntimeError(stderr or f"FFmpeg exited with code {return_code}")
            else:
                os.replace(self.part_path, self.settings.output_path)
        except Exception as exc:
            if not self._cancelled.is_set():
                with self._lock:
                    self.error = str(exc)
            self.part_path.unlink(missing_ok=True)
            if process is not None and process.poll() is None:
                process.kill()
                process.wait()
        finally:
            if self._stderr_file is not None:
                self._stderr_file.close()
            self._done.set()


def write_recording_metadata(path: Path, payload: dict) -> Path:
    metadata_path = path.with_suffix(".json")
    temporary = metadata_path.with_suffix(metadata_path.suffix + ".part")
    document = {
        "version": 1,
        "created_at": datetime.now(timezone.utc).isoformat(),
        **payload,
    }
    temporary.write_text(
        json.dumps(document, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, metadata_path)
    return metadata_path


def settings_to_dict(settings: RecordingSettings) -> dict:
    values = asdict(settings)
    values["output_path"] = str(settings.output_path)
    return values
