from pathlib import Path
from typing import Callable

import yaml

from .custom_types import ImageTypeRegistry
from .frame_index import ImageTopic


class BagOpenError(RuntimeError):
    pass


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
    bag_path = validate_bag_directory(path)
    reader = reader_factory(bag_path)
    registry = type_registry or ImageTypeRegistry()
    topics = [
        ImageTopic(item.name, item.type, registry.get(item.type))
        for item in reader.get_all_topics_and_types()
        if registry.get(item.type) is not None
    ]
    return sorted(topics, key=lambda item: item.name)
