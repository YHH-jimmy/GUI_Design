from dataclasses import dataclass
from types import SimpleNamespace

import pytest

from tum_bag_gui.bag.bag_reader import build_frame_source, build_frame_source_profiled
from tum_bag_gui.bag.bag_reader import BagLoadCancelled
from tum_bag_gui.bag.custom_types import ImageTypeAdapter, ImageTypeRegistry
from tum_bag_gui.bag.topic_scanner import scan_bag_topics, scan_image_topics


@dataclass
class TopicMetadata:
    name: str
    type: str


class FakeReader:
    def __init__(self, messages, topics):
        self.messages = list(messages)
        self.topics = topics
        self.index = 0

    def get_all_topics_and_types(self):
        return self.topics

    def has_next(self):
        return self.index < len(self.messages)

    def read_next(self):
        value = self.messages[self.index]
        self.index += 1
        return value


def bag_dir(tmp_path):
    (tmp_path / "metadata.yaml").write_text(
        "rosbag2_bagfile_information:\n  storage_identifier: sqlite3\n", encoding="utf-8"
    )
    return tmp_path


def message(sec=0, nanosec=0):
    return SimpleNamespace(header=SimpleNamespace(stamp=SimpleNamespace(sec=sec, nanosec=nanosec)))


def test_scans_only_supported_image_topics(tmp_path):
    topics = [
        TopicMetadata("/raw", "sensor_msgs/msg/Image"),
        TopicMetadata("/compressed", "sensor_msgs/msg/CompressedImage"),
        TopicMetadata("/odom", "nav_msgs/msg/Odometry"),
    ]
    found = scan_image_topics(bag_dir(tmp_path), lambda path: FakeReader([], topics))
    assert [topic.name for topic in found] == ["/compressed", "/raw"]


def test_topic_preview_lists_supported_and_unsupported_topics_with_counts(tmp_path):
    path = bag_dir(tmp_path)
    (path / "metadata.yaml").write_text(
        "rosbag2_bagfile_information:\n"
        "  storage_identifier: sqlite3\n"
        "  topics_with_message_count:\n"
        "    - topic_metadata: {name: /raw}\n"
        "      message_count: 12\n"
        "    - topic_metadata: {name: /odom}\n"
        "      message_count: 5\n",
        encoding="utf-8",
    )
    previews = scan_bag_topics(
        path,
        lambda _: FakeReader([], [
            TopicMetadata("/raw", "sensor_msgs/msg/Image"),
            TopicMetadata("/custom", "vendor/msg/Frame"),
            TopicMetadata("/odom", "nav_msgs/msg/Odometry"),
        ]),
        ImageTypeRegistry([ImageTypeAdapter(
            message_type="vendor/msg/Frame", payload_kind="compressed", data_field="data"
        )]),
    )
    assert [(item.name, item.message_count, item.format_label, item.supported) for item in previews] == [
        ("/custom", None, "Custom", True),
        ("/odom", 5, "-", False),
        ("/raw", 12, "Raw", True),
    ]


def test_header_timestamp_priority_and_bag_fallback(tmp_path):
    topics = [TopicMetadata("/raw", "sensor_msgs/msg/Image")]
    messages = [("/raw", b"header", 20_000_000_000), ("/raw", b"bag", 30_000_000_000)]
    decoded = {b"header": message(10, 500_000_000), b"bag": message()}
    source = build_frame_source(
        bag_dir(tmp_path),
        "/raw",
        reader_factory=lambda path: FakeReader(messages, topics),
        message_class_resolver=lambda name: object,
        deserialize_fn=lambda payload, cls: decoded[payload],
    )
    assert source.records[0].timestamp == pytest.approx(10.5)
    assert source.records[0].timestamp_source == "header"
    assert source.records[1].timestamp == pytest.approx(30.0)
    assert source.records[1].timestamp_source == "bag"
    assert source.full_seek_available
    assert source.get_serialized(1) == b"bag"
    assert source.get_serialized(0) == b"header"


def test_payload_over_limit_switches_to_bounded_streaming(tmp_path):
    topics = [TopicMetadata("/raw", "sensor_msgs/msg/Image")]
    first = b"a" * 600_000
    second = b"b" * 600_000
    messages = [("/raw", first, 1_000_000_000), ("/raw", second, 2_000_000_000)]
    source = build_frame_source(
        bag_dir(tmp_path),
        "/raw",
        preload_limit_mb=1,
        reader_factory=lambda path: FakeReader(messages, topics),
        message_class_resolver=lambda name: object,
        deserialize_fn=lambda payload, cls: message(),
    )
    assert not source.full_seek_available
    assert source.summary.payload_mode == "streaming"
    assert "limited seek" in source.summary.warning
    assert source.serialized_cache.total_bytes == 0
    assert all(record.serialized_data is None for record in source.records)
    assert source.get_serialized(0) == first
    assert source.serialized_cache.total_bytes <= 1024 * 1024


def test_frame_index_reports_metadata_based_progress(tmp_path):
    path = bag_dir(tmp_path)
    (path / "metadata.yaml").write_text(
        "rosbag2_bagfile_information:\n"
        "  storage_identifier: sqlite3\n"
        "  topics_with_message_count:\n"
        "    - topic_metadata:\n"
        "        name: /raw\n"
        "      message_count: 2\n",
        encoding="utf-8",
    )
    topics = [TopicMetadata("/raw", "sensor_msgs/msg/Image")]
    messages = [("/raw", b"one", 1_000_000_000), ("/raw", b"two", 2_000_000_000)]
    progress = []

    source = build_frame_source(
        path,
        "/raw",
        reader_factory=lambda bag_path: FakeReader(messages, topics),
        message_class_resolver=lambda name: object,
        deserialize_fn=lambda payload, cls: message(),
        progress_callback=lambda current, total, size: progress.append((current, total, size)),
    )

    assert len(source) == 2
    assert progress[0] == (0, 2, 0)
    assert progress[-1] == (2, 2, 6)


def test_custom_type_scanning_and_configured_timestamp(tmp_path):
    adapter = ImageTypeAdapter(
        message_type="camera_msgs/msg/Frame",
        payload_kind="compressed",
        data_field="jpeg",
        timestamp_field="capture_time_ns",
        timestamp_unit="ns",
    )
    registry = ImageTypeRegistry([adapter])
    topics = [
        TopicMetadata("/custom", "camera_msgs/msg/Frame"),
        TopicMetadata("/odom", "nav_msgs/msg/Odometry"),
    ]
    path = bag_dir(tmp_path)
    found = scan_image_topics(
        path,
        lambda bag_path: FakeReader([], topics),
        type_registry=registry,
    )
    assert [topic.name for topic in found] == ["/custom"]
    assert found[0].adapter == adapter

    custom_message = SimpleNamespace(capture_time_ns=12_250_000_000)
    source = build_frame_source(
        path,
        found[0],
        reader_factory=lambda bag_path: FakeReader(
            [("/custom", b"payload", 20_000_000_000)], topics
        ),
        message_class_resolver=lambda name: object,
        deserialize_fn=lambda payload, cls: custom_message,
        type_registry=registry,
    )
    assert source.records[0].timestamp == pytest.approx(12.25)
    assert source.records[0].timestamp_source == "message:capture_time_ns"
    assert source.adapter == adapter


def test_profiled_frame_builder_records_each_selected_frame(tmp_path):
    topics = [
        TopicMetadata("/raw", "sensor_msgs/msg/Image"),
        TopicMetadata("/odom", "nav_msgs/msg/Odometry"),
    ]
    messages = [
        ("/odom", b"ignored", 500_000_000),
        ("/raw", b"one", 1_000_000_000),
        ("/raw", b"two", 2_000_000_000),
    ]
    timings = []
    clock_values = iter([0, 1_000_000, 3_000_000])
    source = build_frame_source_profiled(
        bag_dir(tmp_path),
        "/raw",
        reader_factory=lambda path: FakeReader(messages, topics),
        message_class_resolver=lambda name: object,
        deserialize_fn=lambda payload, cls: message(),
        clock_ns=lambda: next(clock_values),
        frame_timing_callback=lambda frame, elapsed: timings.append((frame, elapsed)),
    )
    assert len(source) == 2
    assert timings == [(0, 1_000_000), (1, 2_000_000)]
    assert source.get_serialized(0) == b"one"
    assert source.get_serialized(1) == b"two"


def test_frame_builder_applies_selected_topic_filter(tmp_path, monkeypatch):
    applied = []

    class FilterReader(FakeReader):
        def set_filter(self, storage_filter):
            applied.extend(storage_filter.topics)
            self.messages = [
                message for message in self.messages if message[0] in storage_filter.topics
            ]

    monkeypatch.setitem(
        __import__("sys").modules,
        "rosbag2_py",
        SimpleNamespace(
            StorageFilter=lambda topics: SimpleNamespace(topics=list(topics))
        ),
    )
    topics = [
        TopicMetadata("/raw", "sensor_msgs/msg/Image"),
        TopicMetadata("/odom", "nav_msgs/msg/Odometry"),
    ]
    source = build_frame_source(
        bag_dir(tmp_path),
        "/raw",
        reader_factory=lambda path: FilterReader(
            [
                ("/odom", b"ignored", 0),
                ("/raw", b"image", 1_000_000_000),
            ],
            topics,
        ),
        message_class_resolver=lambda name: object,
        deserialize_fn=lambda payload, cls: message(),
    )
    assert applied == ["/raw"]
    assert len(source) == 1


def test_frame_builder_supports_cooperative_cancellation(tmp_path):
    topics = [TopicMetadata("/raw", "sensor_msgs/msg/Image")]
    checks = iter([False, True])
    with pytest.raises(BagLoadCancelled):
        build_frame_source(
            bag_dir(tmp_path),
            "/raw",
            reader_factory=lambda path: FakeReader(
                [
                    ("/raw", b"one", 1_000_000_000),
                    ("/raw", b"two", 2_000_000_000),
                ],
                topics,
            ),
            message_class_resolver=lambda name: object,
            deserialize_fn=lambda payload, cls: message(),
            cancel_callback=lambda: next(checks),
        )
