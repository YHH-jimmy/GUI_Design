from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QStyle,
    QWidget,
)


class InputSummaryBar(QWidget):
    setupRequested = Signal()
    cancelRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.setup_button = QPushButton("Input Setup")
        self.setup_button.setIcon(
            self.style().standardIcon(QStyle.StandardPixmap.SP_FileDialogDetailedView)
        )
        self.setup_button.clicked.connect(self.setupRequested)
        layout.addWidget(self.setup_button)

        self.summary = QLabel("Dataset: None | Image: None | PCD: None | Sync: auto")
        self.summary.setTextInteractionFlags(
            self.summary.textInteractionFlags()
        )
        layout.addWidget(self.summary, 1)

        self.progress = QProgressBar()
        self.progress.setMinimumWidth(280)
        self.progress.setMaximumWidth(520)
        self.progress.setMinimumHeight(22)
        self.progress.hide()
        layout.addWidget(self.progress)

        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self.cancelRequested)
        self.cancel_button.hide()
        layout.addWidget(self.cancel_button)

    def set_summary(self, text: str) -> None:
        self.summary.setText(text)
        self.summary.setToolTip(text)

    def set_loading(self, loading: bool) -> None:
        self.setup_button.setEnabled(not loading)

    def set_progress(
        self,
        visible: bool,
        minimum: int,
        maximum: int,
        value: int,
        text: str,
        cancellable: bool,
    ) -> None:
        self.progress.setRange(minimum, maximum)
        self.progress.setValue(value)
        self.progress.setFormat(text)
        self.progress.setVisible(visible)
        self.cancel_button.setVisible(visible and cancellable)
        self.cancel_button.setEnabled(visible and cancellable)

