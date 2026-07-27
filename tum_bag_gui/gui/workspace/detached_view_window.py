from PySide6.QtCore import QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import QMainWindow, QWidget


class DetachedViewWindow(QMainWindow):
    attachRequested = Signal()
    geometryChanged = Signal()

    def __init__(self, title: str):
        super().__init__(None)
        self.setWindowTitle(title)
        self.setWindowModality(Qt.WindowModality.NonModal)
        self._locked = False
        self._shutting_down = False
        self._saved_constraints: tuple[QSize, QSize] | None = None

    def set_view(self, widget: QWidget) -> None:
        if self.centralWidget() is not None:
            raise RuntimeError("Detached view window is already occupied")
        self.setCentralWidget(widget)

    def take_view(self) -> QWidget:
        widget = self.takeCentralWidget()
        if widget is None:
            raise RuntimeError("Detached view window is empty")
        return widget

    def set_locked(self, locked: bool) -> None:
        locked = bool(locked)
        if locked == self._locked:
            return
        self._locked = locked
        if locked:
            self._saved_constraints = (
                self.minimumSize(),
                self.maximumSize(),
            )
            self.setMinimumSize(self.size())
            self.setMaximumSize(self.size())
            return
        if self._saved_constraints is not None:
            minimum, maximum = self._saved_constraints
            self.setMinimumSize(minimum)
            self.setMaximumSize(maximum)
        self._saved_constraints = None

    def begin_shutdown(self) -> None:
        self._shutting_down = True
        self.set_locked(False)

    def closeEvent(self, event) -> None:
        if self._shutting_down:
            event.accept()
            return
        event.ignore()
        if not self._locked:
            self.attachRequested.emit()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._schedule_geometry_signal()

    def moveEvent(self, event) -> None:
        super().moveEvent(event)
        self._schedule_geometry_signal()

    def event(self, event) -> bool:
        result = super().event(event)
        if event.type() in {
            QEvent.Type.Show,
            QEvent.Type.WindowStateChange,
            QEvent.Type.ScreenChangeInternal,
            QEvent.Type.DevicePixelRatioChange,
        }:
            self._schedule_geometry_signal()
        return result

    def _schedule_geometry_signal(self) -> None:
        QTimer.singleShot(0, self.geometryChanged)
