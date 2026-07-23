from collections import OrderedDict
from dataclasses import dataclass, field
from threading import Lock
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from .custom_types import ImageTypeAdapter


SUPPORTED_IMAGE_TYPES = {
    "sensor_msgs/msg/Image",
    "sensor_msgs/msg/CompressedImage",
}


@dataclass(frozen=True)
class ImageTopic:
    name: str
    message_type: str
    adapter: "ImageTypeAdapter | None" = field(default=None, compare=False, repr=False)


@dataclass(frozen=True)
class ImageFrameRecord:
    frame_index: int
    timestamp: float
    bag_timestamp: float
    topic: str
    message_type: str
    serialized_data: bytes | None = None
    timestamp_source: str = "bag"
    payload_size: int = 0


class PayloadCache:
    """Byte-limited LRU cache kept separate from frame metadata."""

    def __init__(self, max_bytes: int):
        if max_bytes <= 0:
            raise ValueError("max_bytes must be positive")
        self.max_bytes = int(max_bytes)
        self._items: OrderedDict[int, bytes] = OrderedDict()
        self.total_bytes = 0
        self._lock = Lock()

    def __len__(self) -> int:
        with self._lock:
            return len(self._items)

    def get(self, frame_index: int) -> bytes | None:
        with self._lock:
            value = self._items.get(frame_index)
            if value is not None:
                self._items.move_to_end(frame_index)
            return value

    def put(self, frame_index: int, data: bytes) -> bool:
        payload = bytes(data)
        if len(payload) > self.max_bytes:
            return False
        with self._lock:
            old = self._items.pop(frame_index, None)
            if old is not None:
                self.total_bytes -= len(old)
            while self._items and self.total_bytes + len(payload) > self.max_bytes:
                _, evicted = self._items.popitem(last=False)
                self.total_bytes -= len(evicted)
            self._items[frame_index] = payload
            self.total_bytes += len(payload)
            return True

    def clear(self) -> None:
        with self._lock:
            self._items.clear()
            self.total_bytes = 0


class DecodedFrameCache:
    """Byte-limited LRU cache for decoded OpenCV arrays."""

    def __init__(
        self,
        max_items: int | None = None,
        max_bytes: int = 128 * 1024 * 1024,
    ):
        if (max_items is not None and max_items <= 0) or max_bytes <= 0:
            raise ValueError("decoded cache limits must be positive")
        self.max_items = None if max_items is None else int(max_items)
        self.max_bytes = int(max_bytes)
        self._items: OrderedDict[int, np.ndarray] = OrderedDict()
        self.total_bytes = 0

    def get(self, frame_index: int) -> np.ndarray | None:
        value = self._items.get(frame_index)
        if value is not None:
            self._items.move_to_end(frame_index)
        return value

    def put(self, frame_index: int, image: np.ndarray) -> bool:
        if image.nbytes > self.max_bytes:
            return False
        old = self._items.pop(frame_index, None)
        if old is not None:
            self.total_bytes -= old.nbytes
        while self._items and (
            (self.max_items is not None and len(self._items) >= self.max_items)
            or self.total_bytes + image.nbytes > self.max_bytes
        ):
            _, evicted = self._items.popitem(last=False)
            self.total_bytes -= evicted.nbytes
        self._items[frame_index] = image
        self.total_bytes += image.nbytes
        return True

    def clear(self) -> None:
        self._items.clear()
        self.total_bytes = 0
