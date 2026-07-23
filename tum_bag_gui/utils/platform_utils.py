import os
from pathlib import Path


def is_wsl() -> bool:
    release = Path("/proc/sys/kernel/osrelease")
    try:
        return "microsoft" in release.read_text(encoding="utf-8").lower()
    except OSError:
        return False


def graphical_display_available() -> bool:
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
