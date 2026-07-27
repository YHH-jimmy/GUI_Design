from PySide6.QtWidgets import QVBoxLayout, QWidget


class DockedViewContainer(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._view: QWidget | None = None
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(0)

    def set_view(self, widget: QWidget) -> None:
        if self._view is widget:
            self.show()
            return
        if self._view is not None:
            raise RuntimeError("Docked view container is already occupied")
        self._view = widget
        self._layout.addWidget(widget)
        widget.show()
        self.show()

    def take_view(self) -> QWidget:
        if self._view is None:
            raise RuntimeError("Docked view container is empty")
        widget = self._view
        self._view = None
        self._layout.removeWidget(widget)
        self.hide()
        return widget

    def view(self) -> QWidget | None:
        return self._view
