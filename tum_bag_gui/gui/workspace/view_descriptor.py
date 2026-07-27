from dataclasses import dataclass
from typing import Callable

from PySide6.QtWidgets import QWidget


LifecycleHook = Callable[[], None]
SizeProvider = Callable[[], tuple[int, int]]


@dataclass(frozen=True)
class ViewDescriptor:
    view_id: str
    title: str
    widget: QWidget
    detachable: bool = True
    default_size: tuple[int, int] = (900, 700)
    size_provider: SizeProvider | None = None
    before_detach: LifecycleHook | None = None
    after_detach: LifecycleHook | None = None
    before_attach: LifecycleHook | None = None
    after_attach: LifecycleHook | None = None
    refresh: LifecycleHook | None = None

    def __post_init__(self) -> None:
        if not self.view_id or not self.view_id.replace("-", "_").isalnum():
            raise ValueError(f"Invalid view ID: {self.view_id!r}")
        if not self.title.strip():
            raise ValueError("View title must not be empty")
        width, height = self.default_size
        if width <= 0 or height <= 0:
            raise ValueError("View default size must be positive")
