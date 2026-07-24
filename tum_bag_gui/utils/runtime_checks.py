"""Small runtime dependency checks used after the startup splash is visible."""

from collections.abc import Callable
from importlib import import_module


REQUIRED_GUI_MODULES = (
    "pyqtgraph",
    "OpenGL",
    "numpy",
    "cv2",
    "rclpy",
    "rosbag2_py",
    "cv_bridge",
)


def missing_gui_modules(on_checked: Callable[[int, int], None] | None = None) -> list[str]:
    """Return unavailable modules without raising so the GUI can report them together."""
    missing: list[str] = []
    total = len(REQUIRED_GUI_MODULES)
    for index, module_name in enumerate(REQUIRED_GUI_MODULES, start=1):
        try:
            import_module(module_name)
        except ImportError:
            missing.append(module_name)
        if on_checked is not None:
            on_checked(index, total)
    return missing
