import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget


class ImagePanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._source_array: np.ndarray | None = None
        self._source_image: QImage | None = None
        self._source_pixmap: QPixmap | None = None
        self._playing = False
        self.label = QLabel("No image loaded")
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.label.setFrameShape(QFrame.Shape.StyledPanel)
        self.label.setMinimumSize(420, 300)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.label)

    def set_image(self, bgr_image: np.ndarray) -> None:
        image = np.ascontiguousarray(bgr_image)
        if image.ndim != 3 or image.shape[2] != 3 or image.dtype != np.uint8:
            raise ValueError("ImagePanel expects a uint8 BGR image")
        height, width, _ = image.shape
        self._source_array = image
        self._source_image = QImage(
            image.data,
            width,
            height,
            int(image.strides[0]),
            QImage.Format.Format_BGR888,
        )
        self._source_pixmap = QPixmap.fromImage(self._source_image)
        self._refresh_pixmap()

    def set_playing(self, playing: bool) -> None:
        if self._playing != playing:
            self._playing = playing
            self._refresh_pixmap()

    def show_error(self, message: str) -> None:
        self._source_array = None
        self._source_image = None
        self._source_pixmap = None
        self.label.setPixmap(QPixmap())
        self.label.setText(message)

    def clear(self) -> None:
        self.show_error("No image loaded")

    def _refresh_pixmap(self) -> None:
        if self._source_pixmap is None:
            return
        self.label.setText("")
        transform = (
            Qt.TransformationMode.FastTransformation
            if self._playing
            else Qt.TransformationMode.SmoothTransformation
        )
        self.label.setPixmap(
            self._source_pixmap.scaled(
                self.label.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                transform,
            )
        )

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._refresh_pixmap()
