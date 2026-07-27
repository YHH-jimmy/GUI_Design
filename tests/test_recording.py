from io import BytesIO
from pathlib import Path
import time

import pytest

from tum_bag_gui.core.recording import (
    GIB,
    MemorySnapshot,
    RecordingMemoryEstimate,
    RecordingSettings,
    FfmpegVideoWriter,
    assess_recording_memory,
    estimate_recording_memory,
    probe_recording_memory,
    recording_frame_count,
    recording_source_index,
    write_recording_metadata,
)


def test_recording_memory_estimate_uses_bounded_three_frame_queue():
    estimate = estimate_recording_memory(1921, 1081)
    assert (estimate.width, estimate.height) == (1920, 1080)
    assert estimate.frame_bytes == 1920 * 1080 * 4
    assert estimate.queue_frames == 3
    assert estimate.queue_bytes == estimate.frame_bytes * 3
    assert estimate.total_bytes > estimate.queue_bytes


def test_memory_assessment_preserves_system_reserve():
    estimate = estimate_recording_memory(1920, 1080)
    safe = MemorySnapshot(14 * GIB, 2 * GIB)
    unsafe = MemorySnapshot(1 * GIB, 2 * GIB)
    assert assess_recording_memory(estimate, safe)[0] == "safe"
    assert assess_recording_memory(estimate, unsafe)[0] == "unsafe"


def test_memory_probe_touches_and_releases_requested_bytes():
    estimate = RecordingMemoryEstimate(2, 2, 16, 48, 8192)
    snapshot = MemorySnapshot(8 * GIB, 64 * 1024 * 1024)
    result = probe_recording_memory(estimate, snapshot_reader=lambda: snapshot)
    assert result.status == "safe"
    assert result.allocation_succeeded
    assert result.after == snapshot


def test_offline_recording_timeline_repeats_or_skips_source_frames():
    times = [0.0, 0.1, 0.2, 0.3]
    total = recording_frame_count(0.0, 0.3, fps=20.0, playback_speed=1.0)
    assert total == 7
    indices = [
        recording_source_index(times, 0, 3, frame, total, 20.0, 1.0)
        for frame in range(total)
    ]
    assert indices == [0, 0, 1, 1, 2, 2, 3]
    assert recording_frame_count(0.0, 0.3, 10.0, 2.0) == 3


class _Sink:
    def __init__(self):
        self.data = bytearray()

    def write(self, value):
        self.data.extend(value)

    def close(self):
        pass


class _FakeProcess:
    def __init__(self, part_path: Path):
        self.stdin = _Sink()
        self.stderr = BytesIO()
        self._return_code = None
        part_path.write_bytes(b"mp4")

    def poll(self):
        return self._return_code

    def wait(self):
        self._return_code = 0
        return 0

    def terminate(self):
        self._return_code = -15

    def kill(self):
        self._return_code = -9


def test_ffmpeg_writer_bounds_queue_and_atomically_publishes(tmp_path):
    settings = RecordingSettings(
        tmp_path / "video.mp4",
        width=2,
        height=2,
        fps=30.0,
    )
    created = {}

    def factory(command, **_kwargs):
        process = _FakeProcess(Path(command[-1]))
        created["process"] = process
        created["command"] = command
        return process

    writer = FfmpegVideoWriter(
        settings,
        queue_frames=3,
        executable="ffmpeg-test",
        popen_factory=factory,
    )
    writer.start()
    frame = bytes(2 * 2 * 4)
    while not writer.try_submit(frame):
        time.sleep(0.001)
    writer.request_finish()
    deadline = time.monotonic() + 2.0
    while not writer.done and time.monotonic() < deadline:
        time.sleep(0.001)
    assert writer.done
    assert writer.error is None
    assert writer.frames_written == 1
    assert settings.output_path.read_bytes() == b"mp4"
    assert len(created["process"].stdin.data) == len(frame)
    assert created["command"][created["command"].index("-preset") + 1] == "slow"
    assert created["command"][created["command"].index("-crf") + 1] == "16"


def test_recording_metadata_is_json_and_removes_temporary_file(tmp_path):
    video = tmp_path / "video.mp4"
    metadata = write_recording_metadata(video, {"frames_written": 12})
    assert '"version": 1' in metadata.read_text(encoding="utf-8")
    assert '"frames_written": 12' in metadata.read_text(encoding="utf-8")
    assert not (tmp_path / "video.json.part").exists()


@pytest.mark.parametrize(
    "kwargs",
    [
        {"width": 3, "height": 2},
        {"width": 2, "height": 3},
        {"width": 2, "height": 2, "fps": 0.0},
        {"width": 2, "height": 2, "playback_speed": 0.0},
        {"width": 2, "height": 2, "quality": "lossless"},
        {"width": 2, "height": 2, "camera_mode": "orbit"},
    ],
)
def test_recording_settings_reject_invalid_values(tmp_path, kwargs):
    with pytest.raises(ValueError):
        RecordingSettings(output_path=tmp_path / "video.mp4", **kwargs)
