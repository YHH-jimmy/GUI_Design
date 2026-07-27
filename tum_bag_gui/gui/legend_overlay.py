from dataclasses import dataclass

from PySide6.QtCore import QEvent, QRect, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import QWidget


LEGEND_POSITIONS = (
    "top-left",
    "top-right",
    "bottom-right",
    "bottom-left",
)


@dataclass(frozen=True)
class LegendEntry:
    label: str
    color: str


def _legend_font(scale: float) -> QFont:
    font = QFont()
    font.setPixelSize(max(10, round(13 * scale)))
    return font


def legend_rect(
    canvas: QRect,
    entries: tuple[LegendEntry, ...],
    position: str,
    scale: float = 1.0,
) -> QRect:
    if not entries:
        return QRect()
    if position not in LEGEND_POSITIONS:
        raise ValueError(f"Unsupported legend position: {position}")
    scale = max(0.5, float(scale))
    font = _legend_font(scale)
    metrics = QFontMetrics(font)
    padding = round(10 * scale)
    gap = round(8 * scale)
    swatch = round(12 * scale)
    row_height = max(round(22 * scale), metrics.height())
    margin = round(12 * scale)
    text_width = max(metrics.horizontalAdvance(entry.label) for entry in entries)
    width = padding * 2 + swatch + gap + text_width
    height = padding * 2 + row_height * len(entries)

    left = (
        canvas.left() + margin
        if position.endswith("left")
        else canvas.right() - margin - width + 1
    )
    top = (
        canvas.top() + margin
        if position.startswith("top")
        else canvas.bottom() - margin - height + 1
    )
    return QRect(left, top, width, height)


def paint_legend(
    painter: QPainter,
    canvas: QRect,
    entries: tuple[LegendEntry, ...],
    position: str,
    scale: float = 1.0,
) -> QRect:
    bounds = legend_rect(canvas, entries, position, scale)
    if bounds.isNull():
        return bounds
    scale = max(0.5, float(scale))
    padding = round(10 * scale)
    gap = round(8 * scale)
    swatch = round(12 * scale)
    row_height = max(
        round(22 * scale),
        QFontMetrics(_legend_font(scale)).height(),
    )
    radius = round(4 * scale)

    painter.save()
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QColor(255, 255, 255, 55))
        painter.setBrush(QColor(8, 10, 14, 205))
        painter.drawRoundedRect(bounds, radius, radius)
        painter.setFont(_legend_font(scale))
        metrics = painter.fontMetrics()
        for index, entry in enumerate(entries):
            row_top = bounds.top() + padding + index * row_height
            swatch_top = row_top + max(0, (row_height - swatch) // 2)
            swatch_rect = QRect(
                bounds.left() + padding,
                swatch_top,
                swatch,
                swatch,
            )
            painter.setPen(QColor(255, 255, 255, 90))
            painter.setBrush(QColor(entry.color))
            painter.drawRoundedRect(
                swatch_rect,
                max(1, round(2 * scale)),
                max(1, round(2 * scale)),
            )
            painter.setPen(QColor("#f4f6f8"))
            baseline = (
                row_top
                + (row_height - metrics.height()) // 2
                + metrics.ascent()
            )
            painter.drawText(
                bounds.left() + padding + swatch + gap,
                baseline,
                entry.label,
            )
    finally:
        painter.restore()
    return bounds


class LegendOverlay(QWidget):
    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self._entries: tuple[LegendEntry, ...] = ()
        self._position = "top-right"
        self.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents,
            True,
        )
        self.setAttribute(
            Qt.WidgetAttribute.WA_NoSystemBackground,
            True,
        )
        self.setAutoFillBackground(False)
        parent.installEventFilter(self)
        self.setGeometry(parent.rect())
        self.hide()

    def set_legend(
        self,
        entries: tuple[LegendEntry, ...],
        position: str,
    ) -> None:
        if position not in LEGEND_POSITIONS:
            raise ValueError(f"Unsupported legend position: {position}")
        changed = entries != self._entries or position != self._position
        self._entries = entries
        self._position = position
        self.setVisible(bool(entries))
        if changed:
            self.update()
        if entries:
            self.raise_()

    def eventFilter(self, watched, event) -> bool:
        if watched is self.parentWidget() and event.type() in {
            QEvent.Type.Resize,
            QEvent.Type.Show,
        }:
            self.setGeometry(self.parentWidget().rect())
            self.raise_()
        return super().eventFilter(watched, event)

    def paintEvent(self, event) -> None:
        if not self._entries:
            return
        painter = QPainter(self)
        try:
            paint_legend(
                painter,
                self.rect(),
                self._entries,
                self._position,
            )
        finally:
            painter.end()
