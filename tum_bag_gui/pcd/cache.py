from collections import OrderedDict
from threading import Lock

from .reader import PcdCloud


class PcdCloudCache:
    """Byte-limited LRU for local keyframe point clouds."""

    def __init__(self, max_bytes: int):
        if max_bytes <= 0:
            raise ValueError("max_bytes must be positive")
        self.max_bytes = int(max_bytes)
        self.total_bytes = 0
        self._items: OrderedDict[tuple[int, str], PcdCloud] = OrderedDict()
        self._lock = Lock()

    def __len__(self) -> int:
        with self._lock:
            return len(self._items)

    def get(self, key: tuple[int, str]) -> PcdCloud | None:
        with self._lock:
            value = self._items.get(key)
            if value is not None:
                self._items.move_to_end(key)
            return value

    def put(self, key: tuple[int, str], cloud: PcdCloud) -> bool:
        if cloud.nbytes > self.max_bytes:
            return False
        with self._lock:
            old = self._items.pop(key, None)
            if old is not None:
                self.total_bytes -= old.nbytes
            while self._items and self.total_bytes + cloud.nbytes > self.max_bytes:
                _, evicted = self._items.popitem(last=False)
                self.total_bytes -= evicted.nbytes
            self._items[key] = cloud
            self.total_bytes += cloud.nbytes
            return True

    def clear(self) -> None:
        with self._lock:
            self._items.clear()
            self.total_bytes = 0
