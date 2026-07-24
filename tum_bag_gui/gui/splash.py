from pathlib import Path


MINIMUM_SPLASH_MS = 1000


def cover_asset_path() -> Path:
    return Path(__file__).resolve().parents[1] / "assets" / "tum_bag_gui_cover.png"


def remaining_splash_duration_ms(elapsed_ms: int) -> int:
    return max(0, MINIMUM_SPLASH_MS - max(0, int(elapsed_ms)))


def create_startup_splash(app):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QPixmap
    from PySide6.QtWidgets import QProgressBar, QSplashScreen

    pixmap = QPixmap(str(cover_asset_path()))
    if pixmap.isNull():
        raise RuntimeError(f"Unable to load splash image: {cover_asset_path()}")
    screen = app.primaryScreen()
    available = screen.availableGeometry() if screen is not None else None
    max_width = 1100 if available is None else min(1100, int(available.width() * 0.78))
    max_height = 560 if available is None else min(560, int(available.height() * 0.70))
    pixmap = pixmap.scaled(
        max_width,
        max_height,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    splash = QSplashScreen(pixmap)
    progress = QProgressBar(splash)
    progress.setRange(0, 100)
    progress.setTextVisible(False)
    progress.setValue(0)
    margin = max(20, pixmap.width() // 40)
    progress.setGeometry(margin, pixmap.height() - margin - 6, pixmap.width() - margin * 2, 5)
    progress.setStyleSheet(
        "QProgressBar { background: rgba(255, 255, 255, 38); border: 0; }"
        "QProgressBar::chunk { background: #1688ff; border: 0; }"
    )
    splash.show()
    app.processEvents()
    return splash, progress


def set_startup_progress(app, progress, value: int) -> None:
    progress.setValue(max(0, min(100, int(value))))
    app.processEvents()
