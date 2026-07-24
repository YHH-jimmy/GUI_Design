from pathlib import Path
from dataclasses import dataclass
from typing import Callable

import yaml

from .custom_types import ImageTypeRegistry
from .frame_index import ImageTopic


class BagOpenError(RuntimeError):
    pass


@dataclass(frozen=True)
class BagTopicPreview:
    """Metadata-only description of a ROS2 bag topic."""

    name: str
    message_type: str
    message_count: int | None
    adapter: object | None = None

    @property
    def supported(self) -> bool:
        return self.adapter is not None

    @property
    def format_label(self) -> str:
        if self.adapter is None:
            return "-"
        if getattr(self.adapter, "is_builtin", False):
            return "Raw" if self.adapter.payload_kind == "raw" else "Compressed"
        return "Custom"


def validate_bag_directory(path: str | Path) -> Path:
    bag_path = Path(path).expanduser()
    if not bag_path.is_dir():
        raise FileNotFoundError(f"Bag directory does not exist: {bag_path}")
    metadata_path = bag_path / "metadata.yaml"
    if not metadata_path.is_file():
        raise FileNotFoundError(f"metadata.yaml does not exist: {metadata_path}")
    try:
        metadata = yaml.safe_load(metadata_path.read_text(encoding="utf-8")) or {}
        info = metadata.get("rosbag2_bagfile_information", metadata)
        storage_id = info.get("storage_identifier")
    except (OSError, yaml.YAMLError) as exc:
        raise BagOpenError(f"Unable to read rosbag metadata: {exc}") from exc
    if storage_id and storage_id != "sqlite3":
        raise BagOpenError(f"Unsupported bag storage: {storage_id}; V1 supports sqlite3 only")
    return bag_path.resolve()


def topic_message_count(path: str | Path, topic_name: str) -> int | None:
    """Read a topic's expected message count from rosbag metadata when available."""
    metadata_path = Path(path) / "metadata.yaml"
    try:
        metadata = yaml.safe_load(metadata_path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return None
    info = metadata.get("rosbag2_bagfile_information", metadata)
    for item in info.get("topics_with_message_count", []):
        topic_metadata = item.get("topic_metadata") or {}
        if topic_metadata.get("name") == topic_name:
            try:
                count = int(item.get("message_count"))
            except (TypeError, ValueError):
                return None
            return count if count >= 0 else None
    return None


def scan_bag_topics(
    path: str | Path,
    reader_factory: Callable[[str | Path], object] | None = None,
    type_registry: ImageTypeRegistry | None = None,
) -> list[BagTopicPreview]:
    """Scan bag metadata and registry entries without reading any messages."""
    bag_path = validate_bag_directory(path)
    metadata_path = bag_path / "metadata.yaml"
    metadata = yaml.safe_load(metadata_path.read_text(encoding="utf-8")) or {}
    info = metadata.get("rosbag2_bagfile_information", metadata)
    counts: dict[str, int] = {}
    for item in info.get("topics_with_message_count", []):
        topic = item.get("topic_metadata") or {}
        name = topic.get("name")
        try:
            count = int(item.get("message_count"))
        except (TypeError, ValueError):
            continue
        if isinstance(name, str) and count >= 0:
            counts[name] = count
    registry = type_registry or ImageTypeRegistry()
    reader = (reader_factory or open_sequential_reader)(bag_path)
    return sorted(
        [
            BagTopicPreview(
                name=item.name,
                message_type=item.type,
                message_count=counts.get(item.name),
                adapter=registry.get(item.type),
            )
            for item in reader.get_all_topics_and_types()
        ],
        key=lambda item: item.name,
    )


def open_sequential_reader(path: str | Path):
    import rosbag2_py

    reader = rosbag2_py.SequentialReader()
    storage = rosbag2_py.StorageOptions(uri=str(path), storage_id="sqlite3")
    converter = rosbag2_py.ConverterOptions(input_serialization_format="", output_serialization_format="")
    try:
        reader.open(storage, converter)
    except Exception as exc:
        raise BagOpenError(f"Unable to open rosbag {path}: {exc}") from exc
    return reader


def apply_topic_filter(reader: object, topic_name: str) -> bool:
    """Restrict a rosbag2 reader to one topic when the reader supports filters."""
    set_filter = getattr(reader, "set_filter", None)
    if set_filter is None:
        return False
    import rosbag2_py

    set_filter(rosbag2_py.StorageFilter(topics=[topic_name]))
    return True


def scan_image_topics(
    path: str | Path,
    reader_factory: Callable[[str | Path], object] = open_sequential_reader,
    type_registry: ImageTypeRegistry | None = None,
) -> list[ImageTopic]:
    return [
        ImageTopic(item.name, item.message_type, item.adapter)
        for item in scan_bag_topics(path, reader_factory, type_registry)
        if item.supported
    ]
