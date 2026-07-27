from PySide6.QtCore import QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import QDockWidget


class TrajectoryDockWidget(QDockWidget):
    viewportSizeChanged = Signal(int, int)
    _FLOATING_WINDOW_FLAGS = (
        Qt.WindowType.Window
        | Qt.WindowType.WindowTitleHint
        | Qt.WindowType.WindowSystemMenuHint
        | Qt.WindowType.WindowMinMaxButtonsHint
        | Qt.WindowType.WindowCloseButtonHint
        | Qt.WindowType.WindowFullscreenButtonHint
    )

    def __init__(self, panel, parent=None):
        super().__init__("Trajectory / 3D View", parent)
        self.panel = panel
        self.setObjectName("trajectory_dock")
        self.setWidget(panel)
        self.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetMovable
            | QDockWidget.DockWidgetFeature.DockWidgetFloatable
            | QDockWidget.DockWidgetFeature.DockWidgetClosable
        )
        self._recording_locked = False
        self._allow_close = False
        self._saved_constraints: tuple[QSize, QSize, object] | None = None
        self.topLevelChanged.connect(self._top_level_changed)

    def request_floating(self, floating: bool) -> None:
        if not self._recording_locked:
            self.setFloating(bool(floating))
            if floating:
                self._ensure_native_floating_window()

    def _top_level_changed(self, floating: bool) -> None:
        if floating:
            QTimer.singleShot(0, self._ensure_native_floating_window)

    def _ensure_native_floating_window(self) -> None:
        if not self.isFloating():
            return
        if (
            self.windowType() == Qt.WindowType.Window
            and not self.windowFlags() & Qt.WindowType.FramelessWindowHint
        ):
            return
        geometry = self.saveGeometry()
        self.setWindowFlags(self._FLOATING_WINDOW_FLAGS)
        self.restoreGeometry(geometry)
        self.show()

    def set_recording_locked(self, locked: bool) -> None:
        locked = bool(locked)
        if locked == self._recording_locked:
            return
        self._recording_locked = locked
        if locked:
            self._saved_constraints = (
                self.minimumSize(),
                self.maximumSize(),
                self.features(),
            )
            if self.isFloating():
                self.setMinimumSize(self.size())
                self.setMaximumSize(self.size())
            self.setFeatures(QDockWidget.DockWidgetFeature.NoDockWidgetFeatures)
            return
        if self._saved_constraints is not None:
            minimum, maximum, features = self._saved_constraints
            self.setMinimumSize(minimum)
            self.setMaximumSize(maximum)
            self.setFeatures(features)
        self._saved_constraints = None

    def allow_close(self) -> None:
        self._allow_close = True

    def closeEvent(self, event) -> None:
        if self._allow_close:
            event.accept()
            return
        event.ignore()
        if self.isFloating():
            self.setFloating(False)
        self.show()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._schedule_size_signal()

    def moveEvent(self, event) -> None:
        super().moveEvent(event)
        if self.isFloating():
            self._schedule_size_signal()

    def event(self, event) -> bool:
        result = super().event(event)
        if event.type() in {
            QEvent.Type.Show,
            QEvent.Type.ScreenChangeInternal,
            QEvent.Type.DevicePixelRatioChange,
        }:
            self._schedule_size_signal()
        return result

    def _schedule_size_signal(self) -> None:
        QTimer.singleShot(0, self._emit_viewport_size)

    def _emit_viewport_size(self) -> None:
        if self.panel is None:
            return
        width, height = self.panel.recording_frame_size()
        self.viewportSizeChanged.emit(width, height)
