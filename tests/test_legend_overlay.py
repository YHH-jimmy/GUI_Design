import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication

from tum_bag_gui.gui.legend_overlay import (
    LEGEND_POSITIONS,
    LegendEntry,
    legend_rect,
    paint_legend,
)


def app():
    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize("position", LEGEND_POSITIONS)
def test_legend_rect_stays_inside_requested_corner(position):
    application = app()
    canvas = QRect(0, 0, 640, 480)
    entries = (
        LegendEntry("GT", "#00ff00"),
        LegendEntry("Corner", "#ffaa00"),
    )
    bounds = legend_rect(canvas, entries, position)
    assert canvas.contains(bounds)
    assert (bounds.center().x() < canvas.center().x()) == position.endswith(
        "left"
    )
    assert (bounds.center().y() < canvas.center().y()) == position.startswith(
        "top"
    )


def test_legend_renderer_draws_entries_and_rejects_invalid_position():
    application = app()
    image = QImage(320, 240, QImage.Format.Format_RGBA8888)
    image.fill(QColor("#ffffff"))
    entries = (LegendEntry("EST", "#55007f"),)
    painter = QPainter(image)
    try:
        bounds = paint_legend(
            painter,
            image.rect(),
            entries,
            "bottom-right",
        )
    finally:
        painter.end()
    assert not bounds.isNull()
    assert QColor(image.pixel(bounds.center())) != QColor("#ffffff")
    assert legend_rect(image.rect(), (), "top-right").isNull()
    with pytest.raises(ValueError, match="Unsupported legend position"):
        legend_rect(image.rect(), entries, "center")
