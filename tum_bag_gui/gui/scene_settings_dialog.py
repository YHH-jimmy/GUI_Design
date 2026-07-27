from dataclasses import dataclass

from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QPushButton,
    QVBoxLayout,
)

from tum_bag_gui.core.appearance import (
    DEFAULT_SCENE_BACKGROUND_COLOR,
    DEFAULT_SCENE_GRID_COLOR,
)
from .legend_overlay import LEGEND_POSITIONS


@dataclass(frozen=True)
class SceneSettings:
    background_color: str = DEFAULT_SCENE_BACKGROUND_COLOR
    grid_color: str = DEFAULT_SCENE_GRID_COLOR
    grid_alpha: float = 0.35
    grid_spacing: float | None = None
    grid_plane: str = "xy"
    grid_offset: float = 0.0
    legend_enabled: bool = True
    legend_position: str = "top-right"


class SceneSettingsDialog(QDialog):
    def __init__(self, settings: SceneSettings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("3D Scene Settings")
        self._background_color = settings.background_color
        self._grid_color = settings.grid_color
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.background_button = self._color_button("background")
        self.grid_color_button = self._color_button("grid")
        self.grid_alpha = QDoubleSpinBox()
        self.grid_alpha.setRange(0.0, 1.0)
        self.grid_alpha.setSingleStep(0.05)
        self.grid_alpha.setValue(settings.grid_alpha)
        self.auto_spacing = QCheckBox("Auto")
        self.auto_spacing.setChecked(settings.grid_spacing is None)
        self.grid_spacing = QDoubleSpinBox()
        self.grid_spacing.setRange(0.1, 1000.0)
        self.grid_spacing.setDecimals(2)
        self.grid_spacing.setSingleStep(0.1)
        self.grid_spacing.setSuffix(" m")
        self.grid_spacing.setValue(1.0 if settings.grid_spacing is None else settings.grid_spacing)
        self.grid_spacing.setEnabled(not self.auto_spacing.isChecked())
        self.auto_spacing.toggled.connect(lambda auto: self.grid_spacing.setEnabled(not auto))
        self.grid_plane = QComboBox()
        self.grid_plane.addItem("XY", "xy")
        self.grid_plane.addItem("XZ", "xz")
        self.grid_plane.addItem("YZ", "yz")
        self.grid_plane.setCurrentIndex(max(0, self.grid_plane.findData(settings.grid_plane)))
        self.grid_offset = QDoubleSpinBox()
        self.grid_offset.setRange(-10000.0, 10000.0)
        self.grid_offset.setDecimals(2)
        self.grid_offset.setSingleStep(0.1)
        self.grid_offset.setSuffix(" m")
        self.grid_offset.setValue(settings.grid_offset)
        self.legend_enabled = QCheckBox("Show color legend")
        self.legend_enabled.setChecked(settings.legend_enabled)
        self.legend_position = QComboBox()
        for value in LEGEND_POSITIONS:
            self.legend_position.addItem(
                value.replace("-", " ").title(),
                value,
            )
        self.legend_position.setCurrentIndex(
            max(
                0,
                self.legend_position.findData(settings.legend_position),
            )
        )
        self.legend_position.setEnabled(settings.legend_enabled)
        self.legend_enabled.toggled.connect(
            self.legend_position.setEnabled
        )
        form.addRow("Background", self.background_button)
        form.addRow("Grid color", self.grid_color_button)
        form.addRow("Grid opacity", self.grid_alpha)
        form.addRow("Grid spacing", self.auto_spacing)
        form.addRow("Fixed spacing", self.grid_spacing)
        form.addRow("Grid plane", self.grid_plane)
        form.addRow("Grid offset", self.grid_offset)
        form.addRow("Legend", self.legend_enabled)
        form.addRow("Legend position", self.legend_position)
        layout.addLayout(form)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Apply
        )
        buttons.rejected.connect(self.reject)
        buttons.button(QDialogButtonBox.StandardButton.Apply).clicked.connect(self.accept)
        layout.addWidget(buttons)
        self._update_color_button("background")
        self._update_color_button("grid")

    def _color_button(self, target: str) -> QPushButton:
        button = QPushButton()
        button.setFixedSize(36, 24)
        button.setToolTip(f"Choose {target} color")
        button.clicked.connect(lambda: self._choose_color(target))
        return button

    def _choose_color(self, target: str) -> None:
        current = self._background_color if target == "background" else self._grid_color
        selected = QColorDialog.getColor(QColor(current), self, f"Select {target} color")
        if not selected.isValid():
            return
        if target == "background":
            self._background_color = selected.name()
        else:
            self._grid_color = selected.name()
        self._update_color_button(target)

    def _update_color_button(self, target: str) -> None:
        color = self._background_color if target == "background" else self._grid_color
        button = self.background_button if target == "background" else self.grid_color_button
        button.setStyleSheet(f"background-color: {color}; border: 1px solid #555;")

    def settings(self) -> SceneSettings:
        return SceneSettings(
            background_color=self._background_color,
            grid_color=self._grid_color,
            grid_alpha=self.grid_alpha.value(),
            grid_spacing=None if self.auto_spacing.isChecked() else self.grid_spacing.value(),
            grid_plane=str(self.grid_plane.currentData()),
            grid_offset=self.grid_offset.value(),
            legend_enabled=self.legend_enabled.isChecked(),
            legend_position=str(self.legend_position.currentData()),
        )
