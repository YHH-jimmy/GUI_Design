from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from typing import Callable

from .custom_types import ImageTypeAdapter, ImageTypeRegistry, resolve_field
from .frame_index import ImageFrameRecord, ImageTopic, PayloadCache
from .topic_scanner import (
    apply_topic_filter,
    open_sequential_reader,
    topic_message_count,
    validate_bag_directory,
)


class BagLoadCancelled(RuntimeError):
    pass


def _check_cancelled(cancel_callback: Callable[[], bool] | None) -> None:
    if cancel_callback is not None and cancel_callback():
        raise BagLoadCancelled("Bag loading was cancelled")


@dataclass(frozen=True)
class FrameIndexSummary:
    frame_count: int
    total_payload_bytes: int
    payload_mode: str
    warning: str | None


def _default_message_class(message_type: str):
    from rosidl_runtime_py.utilities import get_message

    return get_message(message_type)


def _default_deserialize(payload: bytes, message_class):
    from rclpy.serialization import deserialize_message

    return deserialize_message(payload, message_class)


def _effective_timestamp(
    message: object,
    bag_timestamp: float,
    adapter: ImageTypeAdapter,
) -> tuple[float, str]:
    if adapter.timestamp_field:
        try:
            stamp = resolve_field(message, adapter.timestamp_field)
        except AttributeError as exc:
            raise ValueError(
                f"Timestamp field '{adapter.timestamp_field}' does not exist in "
                f"{adapter.message_type}"
            ) from exc
        if isinstance(stamp, (int, float)) and not isinstance(stamp, bool):
            unit_scale = {
                None: 1.0,
                "sec": 1.0,
                "ms": 1e-3,
                "us": 1e-6,
                "ns": 1e-9,
            }[adapter.timestamp_unit]
            timestamp = float(stamp) * unit_scale
            if timestamp > 0:
                return timestamp, f"message:{adapter.timestamp_field}"
        else:
            sec = getattr(stamp, "sec", None)
            nanosec = getattr(stamp, "nanosec", None)
            if isinstance(sec, int) and isinstance(nanosec, int) and 0 <= nanosec < 1_000_000_000:
                timestamp = sec + nanosec * 1e-9
                if timestamp > 0:
                    source = "header" if adapter.timestamp_field == "header.stamp" else f"message:{adapter.timestamp_field}"
                    return float(timestamp), source
    return float(bag_timestamp), "bag"


class BagFrameSource:
    """Frame metadata plus bounded payload access over SequentialReader."""

    def __init__(
        self,
        bag_path: Path,
        topic: ImageTopic,
        records: list[ImageFrameRecord],
        serialized_cache: PayloadCache,
        summary: FrameIndexSummary,
        reader_factory: Callable[[str | Path], object],
        adapter: ImageTypeAdapter,
    ):
        self.bag_path = bag_path
        self.topic = topic
        self.records = records
        self.serialized_cache = serialized_cache
        self.summary = summary
        self.reader_factory = reader_factory
        self.adapter = adapter
        self._stream_reader = None
        self._stream_next_index = 0
        self._stream_lock = Lock()

    @property
    def full_seek_available(self) -> bool:
        return self.summary.payload_mode == "preloaded"

    def __len__(self) -> int:
        return len(self.records)

    def reset_stream(self) -> None:
        with self._stream_lock:
            self._stream_reader = self.reader_factory(self.bag_path)
            apply_topic_filter(self._stream_reader, self.topic.name)
            self._stream_next_index = 0

    def get_serialized(self, frame_index: int) -> bytes:
        if frame_index < 0 or frame_index >= len(self.records):
            raise IndexError(f"Frame index out of range: {frame_index}")
        cached = self.serialized_cache.get(frame_index)
        if cached is not None:
            return cached
        if self.full_seek_available:
            raise RuntimeError(f"Preloaded payload is unexpectedly missing for frame {frame_index}")

        with self._stream_lock:
            if self._stream_reader is None or frame_index < self._stream_next_index:
                self._stream_reader = self.reader_factory(self.bag_path)
                apply_topic_filter(self._stream_reader, self.topic.name)
                self._stream_next_index = 0
            while self._stream_reader.has_next():
                topic, payload, _ = self._stream_reader.read_next()
                if topic != self.topic.name:
                    continue
                current_index = self._stream_next_index
                self._stream_next_index += 1
                if current_index == frame_index:
                    data = bytes(payload)
                    self.serialized_cache.put(frame_index, data)
                    return data
        raise RuntimeError(f"Unable to read frame {frame_index} from rosbag")


def build_frame_source(
    path: str | Path,
    topic: ImageTopic | str,
    preload_limit_mb: int = 512,
    reader_factory: Callable[[str | Path], object] = open_sequential_reader,
    message_class_resolver: Callable[[str], object] = _default_message_class,
    deserialize_fn: Callable[[bytes, object], object] = _default_deserialize,
    progress_callback: Callable[[int, int, int], None] | None = None,
    type_registry: ImageTypeRegistry | None = None,
    cancel_callback: Callable[[], bool] | None = None,
) -> BagFrameSource:
    if preload_limit_mb <= 0:
        raise ValueError("preload_limit_mb must be positive")
    bag_path = validate_bag_directory(path)
    reader = reader_factory(bag_path)
    topic_map = {item.name: item.type for item in reader.get_all_topics_and_types()}
    topic_name = topic.name if isinstance(topic, ImageTopic) else topic
    message_type = topic_map.get(topic_name)
    if message_type is None:
        raise ValueError(f"Image topic does not exist in bag: {topic_name}")
    registry = type_registry or ImageTypeRegistry()
    supplied_adapter = topic.adapter if isinstance(topic, ImageTopic) else None
    if supplied_adapter is not None and supplied_adapter.message_type != message_type:
        raise ValueError(
            f"Image topic type changed from {supplied_adapter.message_type} to {message_type}"
        )
    adapter = supplied_adapter or registry.require(message_type)
    image_topic = ImageTopic(topic_name, message_type, adapter)
    apply_topic_filter(reader, topic_name)
    message_class = message_class_resolver(message_type)
    expected_frames = topic_message_count(bag_path, topic_name) or 0
    limit_bytes = int(preload_limit_mb * 1024 * 1024)
    payload_cache = PayloadCache(limit_bytes)
    records: list[ImageFrameRecord] = []
    total_payload_bytes = 0
    preloading = True
    if progress_callback is not None:
        progress_callback(0, expected_frames, 0)

    while reader.has_next():
        _check_cancelled(cancel_callback)
        current_topic, serialized, bag_timestamp_ns = reader.read_next()
        if current_topic != topic_name:
            continue
        payload = bytes(serialized)
        total_payload_bytes += len(payload)
        try:
            message = deserialize_fn(payload, message_class)
        except Exception as exc:
            raise RuntimeError(
                f"Unable to deserialize ROS message on {topic_name} at frame {len(records)}: {exc}"
            ) from exc
        bag_timestamp = float(bag_timestamp_ns) * 1e-9
        timestamp, source = _effective_timestamp(message, bag_timestamp, adapter)
        frame_index = len(records)
        records.append(
            ImageFrameRecord(
                frame_index=frame_index,
                timestamp=timestamp,
                bag_timestamp=bag_timestamp,
                topic=topic_name,
                message_type=message_type,
                serialized_data=None,
                timestamp_source=source,
                payload_size=len(payload),
            )
        )
        if progress_callback is not None and (len(records) == 1 or len(records) % 25 == 0):
            progress_callback(len(records), expected_frames, total_payload_bytes)
        if preloading and total_payload_bytes <= limit_bytes:
            payload_cache.put(frame_index, payload)
        elif preloading:
            preloading = False
            payload_cache.clear()

    _check_cancelled(cancel_callback)
    if not records:
        raise RuntimeError(f"Selected image topic contains no messages: {topic_name}")
    if progress_callback is not None:
        progress_callback(len(records), len(records), total_payload_bytes)
    mode = "preloaded" if preloading else "streaming"
    warning = None
    if not preloading:
        warning = (
            f"Image payload is approximately {total_payload_bytes / (1024 * 1024):.1f} MB, above the "
            f"{preload_limit_mb} MB limit. Streaming / limited seek mode is active."
        )
    summary = FrameIndexSummary(len(records), total_payload_bytes, mode, warning)
    return BagFrameSource(
        bag_path,
        image_topic,
        records,
        payload_cache,
        summary,
        reader_factory,
        adapter,
    )


def build_frame_source_profiled(
    path: str | Path,
    topic: ImageTopic | str,
    preload_limit_mb: int = 512,
    reader_factory: Callable[[str | Path], object] = open_sequential_reader,
    message_class_resolver: Callable[[str], object] = _default_message_class,
    deserialize_fn: Callable[[bytes, object], object] = _default_deserialize,
    progress_callback: Callable[[int, int, int], None] | None = None,
    type_registry: ImageTypeRegistry | None = None,
    clock_ns: Callable[[], int] | None = None,
    frame_timing_callback: Callable[[int, int], None] | None = None,
    cancel_callback: Callable[[], bool] | None = None,
) -> BagFrameSource:
    """Detailed-only frame index path; normal builds never enter this timed loop."""
    if clock_ns is None or frame_timing_callback is None:
        raise ValueError("Detailed frame profiling requires a clock and timing callback")
    if preload_limit_mb <= 0:
        raise ValueError("preload_limit_mb must be positive")
    bag_path = validate_bag_directory(path)
    reader = reader_factory(bag_path)
    topic_map = {item.name: item.type for item in reader.get_all_topics_and_types()}
    topic_name = topic.name if isinstance(topic, ImageTopic) else topic
    message_type = topic_map.get(topic_name)
    if message_type is None:
        raise ValueError(f"Image topic does not exist in bag: {topic_name}")
    registry = type_registry or ImageTypeRegistry()
    supplied_adapter = topic.adapter if isinstance(topic, ImageTopic) else None
    if supplied_adapter is not None and supplied_adapter.message_type != message_type:
        raise ValueError(
            f"Image topic type changed from {supplied_adapter.message_type} to {message_type}"
        )
    adapter = supplied_adapter or registry.require(message_type)
    image_topic = ImageTopic(topic_name, message_type, adapter)
    apply_topic_filter(reader, topic_name)
    message_class = message_class_resolver(message_type)
    expected_frames = topic_message_count(bag_path, topic_name) or 0
    limit_bytes = int(preload_limit_mb * 1024 * 1024)
    payload_cache = PayloadCache(limit_bytes)
    records: list[ImageFrameRecord] = []
    total_payload_bytes = 0
    preloading = True
    if progress_callback is not None:
        progress_callback(0, expected_frames, 0)

    frame_started_ns = clock_ns()
    while reader.has_next():
        _check_cancelled(cancel_callback)
        current_topic, serialized, bag_timestamp_ns = reader.read_next()
        if current_topic != topic_name:
            continue
        frame_index = len(records)
        try:
            payload = bytes(serialized)
            total_payload_bytes += len(payload)
            try:
                message = deserialize_fn(payload, message_class)
            except Exception as exc:
                raise RuntimeError(
                    f"Unable to deserialize ROS message on {topic_name} at frame "
                    f"{frame_index}: {exc}"
                ) from exc
            bag_timestamp = float(bag_timestamp_ns) * 1e-9
            timestamp, source = _effective_timestamp(message, bag_timestamp, adapter)
            records.append(
                ImageFrameRecord(
                    frame_index=frame_index,
                    timestamp=timestamp,
                    bag_timestamp=bag_timestamp,
                    topic=topic_name,
                    message_type=message_type,
                    serialized_data=None,
                    timestamp_source=source,
                    payload_size=len(payload),
                )
            )
            if progress_callback is not None and (len(records) == 1 or len(records) % 25 == 0):
                progress_callback(len(records), expected_frames, total_payload_bytes)
            if preloading and total_payload_bytes <= limit_bytes:
                payload_cache.put(frame_index, payload)
            elif preloading:
                preloading = False
                payload_cache.clear()
        finally:
            frame_finished_ns = clock_ns()
            frame_timing_callback(frame_index, max(0, frame_finished_ns - frame_started_ns))
            frame_started_ns = frame_finished_ns

    _check_cancelled(cancel_callback)
    if not records:
        raise RuntimeError(f"Selected image topic contains no messages: {topic_name}")
    if progress_callback is not None:
        progress_callback(len(records), len(records), total_payload_bytes)
    mode = "preloaded" if preloading else "streaming"
    warning = None
    if not preloading:
        warning = (
            f"Image payload is approximately {total_payload_bytes / (1024 * 1024):.1f} MB, above the "
            f"{preload_limit_mb} MB limit. Streaming / limited seek mode is active."
        )
    summary = FrameIndexSummary(len(records), total_payload_bytes, mode, warning)
    return BagFrameSource(
        bag_path,
        image_topic,
        records,
        payload_cache,
        summary,
        reader_factory,
        adapter,
    )
