from dataclasses import replace
from datetime import datetime
import os
from pathlib import Path

import numpy as np
import pyqtgraph as pg
import pyqtgraph.opengl as gl
from PySide6.QtCore import QEvent, QRect, Qt, Signal
from PySide6.QtGui import (
    QActionGroup,
    QColor,
    QImage,
    QPainter,
    QVector3D,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from tum_bag_gui.core.appearance import (
    DEFAULT_CORNER_COLOR,
    DEFAULT_ESTIMATION_COLOR,
    DEFAULT_GT_COLOR,
    DEFAULT_SURF_COLOR,
)

from .scene_settings_dialog import SceneSettings, SceneSettingsDialog
from .legend_overlay import (
    LEGEND_POSITIONS,
    LegendEntry,
    LegendOverlay,
    legend_rect,
    paint_legend,
)


VIEW_AXES = {
    "xy": (0, 1, "X", "Y"),
    "xz": (0, 2, "X", "Z"),
    "yz": (1, 2, "Y", "Z"),
}
TRAJECTORY_VIEWS = ("xy", "xz", "yz", "xyz", "top", "third")
DISPLAY_FRAMES = ("native", "ned-to-enu")


class TrajectoryPanel(QWidget):
    viewChanged = Signal(str)
    mapSettingsChanged = Signal()
    usePcdAsEstRequested = Signal()
    appearanceChanged = Signal()
    sceneSettingsChanged = Signal()
    screenshotSaved = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._full_gt = np.empty((0, 3), dtype=np.float64)
        self._full_estimation = np.empty((0, 3), dtype=np.float64)
        self._gt_history = np.empty((0, 3), dtype=np.float64)
        self._estimation_history = np.empty((0, 3), dtype=np.float64)
        self._gt_current: np.ndarray | None = None
        self._estimation_current: np.ndarray | None = None
        self._reference = np.empty((0, 3), dtype=np.float64)
        self._map_corner = np.empty((0, 3), dtype=np.float32)
        self._map_surf = np.empty((0, 3), dtype=np.float32)
        self._lio_trajectory = np.empty((0, 3), dtype=np.float32)
        self._map_keyframe_index = -1
        self._map_voxel_size = 0.0
        self._corner_chunks = []
        self._surf_chunks = []
        self.current_view = "xy"
        self._follow_last_position: np.ndarray | None = None
        self._programmatic_camera_update = False
        self._recording_locked = False
        self._colors = {
            "gt": DEFAULT_GT_COLOR,
            "estimation": DEFAULT_ESTIMATION_COLOR,
            "corner": DEFAULT_CORNER_COLOR,
            "surf": DEFAULT_SURF_COLOR,
        }
        self._line_widths = {"gt": 1.0, "estimation": 1.0}
        self._scene_settings = SceneSettings()

        controls = QHBoxLayout()
        controls.addWidget(QLabel("View"))
        self.view_selector = QComboBox()
        self.view_selector.addItem("XY", "xy")
        self.view_selector.addItem("XZ", "xz")
        self.view_selector.addItem("YZ", "yz")
        self.view_selector.addItem("Free 3D", "xyz")
        self.view_selector.addItem("Top", "top")
        self.view_selector.addItem("Third", "third")
        self.view_selector.setToolTip("Select a 2D projection or interactive 3D trajectory view")
        self.view_selector.currentIndexChanged.connect(
            lambda index: self.set_view(str(self.view_selector.itemData(index)))
        )
        controls.addWidget(self.view_selector)
        self.follow = self._toggle("Follow", False, controls)
        self.follow_target = QComboBox()
        self.follow_target.addItem("EST", "estimation")
        self.follow_target.addItem("GT", "gt")
        self.follow_target.setToolTip("Center the selected trajectory while playing")
        controls.addWidget(self.follow_target)
        controls.addWidget(QLabel("Display frame"))
        self.display_frame = QComboBox()
        self.display_frame.addItem("Native", "native")
        self.display_frame.addItem("NED to ENU (Z-up)", "ned-to-enu")
        self.display_frame.setToolTip(
            "Change the displayed axis convention without modifying source data"
        )
        controls.addWidget(self.display_frame)
        self.show_full_gt = self._toggle("Full GT", True, controls)
        self.show_full_est = self._toggle("Full EST", True, controls)
        self.show_gt_history = self._toggle("GT history", True, controls)
        self.show_est_history = self._toggle("EST history", True, controls)
        self.show_error = self._toggle("Error line", True, controls)
        self.auto_range = self._toggle("Auto range", True, controls)
        controls.addStretch(1)

        appearance_controls = QHBoxLayout()
        appearance_controls.addWidget(QLabel("GT"))
        self.gt_color_button = self._color_button("gt", appearance_controls)
        self.gt_line_style = self._line_style_selector(appearance_controls)
        self.gt_line_width = self._line_width_selector(appearance_controls)
        appearance_controls.addWidget(QLabel("EST"))
        self.estimation_color_button = self._color_button("estimation", appearance_controls)
        self.estimation_line_style = self._line_style_selector(appearance_controls)
        self.estimation_line_width = self._line_width_selector(appearance_controls)
        appearance_controls.addStretch(1)

        map_controls = QHBoxLayout()
        map_controls.addWidget(QLabel("PCD"))
        self.show_corner = self._toggle("Corner", True, map_controls)
        self.show_surf = self._toggle("Surf", True, map_controls)
        self.show_lio_trajectory = self._toggle("LIO trajectory", True, map_controls)
        map_controls.addWidget(QLabel("Corner color"))
        self.corner_color_button = self._color_button("corner", map_controls)
        map_controls.addWidget(QLabel("Surf color"))
        self.surf_color_button = self._color_button("surf", map_controls)
        map_controls.addWidget(QLabel("Quality"))
        self.map_quality = QComboBox()
        self.map_quality.addItem("Auto", "auto")
        self.map_quality.addItem("Full", "full")
        self.map_quality.addItem("0.1 m", "voxel-0.1")
        self.map_quality.addItem("0.2 m", "voxel-0.2")
        self.map_quality.addItem("0.5 m", "voxel-0.5")
        map_controls.addWidget(self.map_quality)
        map_controls.addWidget(QLabel("Point size"))
        self.map_point_size = QDoubleSpinBox()
        self.map_point_size.setRange(1.0, 10.0)
        self.map_point_size.setValue(2.0)
        self.map_point_size.setSingleStep(0.5)
        map_controls.addWidget(self.map_point_size)
        self.scene_settings_button = QPushButton("Scene...")
        self.scene_settings_button.setToolTip("Configure the 3D background and grid")
        self.scene_settings_button.clicked.connect(self._open_scene_settings)
        map_controls.addWidget(self.scene_settings_button)
        self.use_as_est_button = QPushButton("Use as EST")
        self.use_as_est_button.setEnabled(False)
        self.use_as_est_button.clicked.connect(self.usePcdAsEstRequested)
        map_controls.addWidget(self.use_as_est_button)
        map_controls.addStretch(1)

        self.plot = pg.PlotWidget(background="#171a1f")
        self.plot.setAspectLocked(True)
        self.plot.showGrid(x=True, y=True, alpha=0.25)
        self.plot.addLegend(offset=(10, 10))
        self.full_gt_item = self.plot.plot(name="GT full")
        self.full_est_item = self.plot.plot(name="EST full")
        self.gt_history_item = self.plot.plot(name="GT history")
        self.est_history_item = self.plot.plot(name="EST history")
        self.gt_current_item = self.plot.plot(
            pen=None, symbol="o", symbolBrush=self._colors["gt"], symbolPen="#ffffff", symbolSize=10
        )
        self.est_current_item = self.plot.plot(
            pen=None, symbol="o", symbolBrush=self._colors["estimation"], symbolPen="#ffffff", symbolSize=10
        )
        self.error_item = self.plot.plot(
            pen=pg.mkPen("#ff5d5d", width=2, style=pg.QtCore.Qt.PenStyle.DashLine)
        )
        self.start_item = self.plot.plot(
            pen=None, symbol="t1", symbolBrush="#ffd166", symbolPen=None, symbolSize=12
        )
        self.end_item = self.plot.plot(
            pen=None, symbol="s", symbolBrush="#ef476f", symbolPen=None, symbolSize=9
        )

        self.gl_plot = gl.GLViewWidget()
        self.gl_plot.setBackgroundColor("#171a1f")
        self.gl_plot.setCameraPosition(distance=20, elevation=25, azimuth=45)
        self.legend_overlay = LegendOverlay(self.gl_plot)
        self.gl_plot.setContextMenuPolicy(
            Qt.ContextMenuPolicy.CustomContextMenu
        )
        self.gl_plot.customContextMenuRequested.connect(
            self._open_3d_context_menu
        )
        self.plot.viewport().installEventFilter(self)
        self.gl_plot.installEventFilter(self)
        self.gl_grid = gl.GLGridItem()
        self.gl_grid.setSize(20, 20, 1)
        self.gl_grid.setSpacing(1, 1, 1)
        self.gl_axis = gl.GLAxisItem()
        self.gl_axis.setSize(5, 5, 5)
        self.gl_plot.addItem(self.gl_grid)
        self.gl_plot.addItem(self.gl_axis)
        self._apply_scene_settings()
        self.full_gt_3d = self._line_3d(self._gl_color("gt", 0.55), 1)
        self.full_est_3d = self._line_3d(self._gl_color("estimation", 0.55), 1)
        self.gt_history_3d = self._line_3d(self._gl_color("gt"), 3)
        self.est_history_3d = self._line_3d(self._gl_color("estimation"), 3)
        # Some OpenGL drivers clamp GL line width to one pixel.  These point layers
        # preserve a visible user-selected width in the 3D PCD view.
        self.full_gt_width_3d = self._scatter_3d(self._gl_color("gt", 0.55), 1)
        self.full_est_width_3d = self._scatter_3d(self._gl_color("estimation", 0.55), 1)
        self.gt_history_width_3d = self._scatter_3d(self._gl_color("gt"), 3)
        self.est_history_width_3d = self._scatter_3d(self._gl_color("estimation"), 3)
        self.error_3d = self._line_3d((1.0, 0.36, 0.36, 1.0), 2)
        self.gt_current_3d = self._scatter_3d(self._gl_color("gt"), 10)
        self.est_current_3d = self._scatter_3d(self._gl_color("estimation"), 10)
        self.start_3d = self._scatter_3d((1.0, 0.82, 0.4, 1.0), 11)
        self.end_3d = self._scatter_3d((0.94, 0.28, 0.44, 1.0), 9)
        self.lio_trajectory_3d = self._line_3d((1.0, 0.82, 0.4, 1.0), 2)
        self.lio_current_3d = self._scatter_3d((1.0, 1.0, 1.0, 1.0), 9)

        self.view_stack = QStackedWidget()
        self.view_stack.addWidget(self.plot)
        self.view_stack.addWidget(self.gl_plot)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(controls)
        layout.addLayout(appearance_controls)
        layout.addLayout(map_controls)
        layout.addWidget(self.view_stack, 1)

        for toggle in (
            self.show_full_gt,
            self.show_full_est,
            self.show_gt_history,
            self.show_est_history,
            self.show_error,
            self.show_corner,
            self.show_surf,
            self.show_lio_trajectory,
        ):
            toggle.toggled.connect(self._apply_visibility)
        self.map_quality.currentIndexChanged.connect(self.mapSettingsChanged)
        self.map_point_size.valueChanged.connect(self._map_point_size_changed)
        self.auto_range.toggled.connect(self._auto_range_changed)
        self.display_frame.currentIndexChanged.connect(
            self._display_frame_changed
        )
        self.follow.toggled.connect(self._follow_toggled)
        self.gt_line_style.currentIndexChanged.connect(self._apply_appearance)
        self.estimation_line_style.currentIndexChanged.connect(self._apply_appearance)
        self.gt_line_width.valueChanged.connect(self._line_width_changed)
        self.estimation_line_width.valueChanged.connect(self._line_width_changed)
        self._apply_appearance()
        self.set_view("xy")

    @staticmethod
    def _is_3d_view(view: str) -> bool:
        return view in {"xyz", "top", "third"}

    def is_3d_view(self) -> bool:
        return self._is_3d_view(self.current_view)

    def recording_frame_size(self) -> tuple[int, int]:
        ratio = float(self.gl_plot.devicePixelRatioF())
        width = max(2, int(self.gl_plot.width() * ratio))
        height = max(2, int(self.gl_plot.height() * ratio))
        return width // 2 * 2, height // 2 * 2

    def capture_3d_image(self, width: int, height: int) -> QImage:
        self.gl_plot.update()
        image = self.gl_plot.grabFramebuffer()
        if image.isNull():
            raise RuntimeError("OpenGL framebuffer capture returned an empty image")
        if image.width() != width or image.height() != height:
            image = image.scaled(
                width,
                height,
                Qt.AspectRatioMode.IgnoreAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        image = image.convertToFormat(QImage.Format.Format_RGBA8888)
        self._paint_legend_on_image(image)
        return image

    def _open_3d_context_menu(self, position) -> None:
        menu = QMenu(self.gl_plot)
        legend_action = menu.addAction("Show legend")
        legend_action.setCheckable(True)
        legend_action.setChecked(
            self._scene_settings.legend_enabled
        )
        legend_action.toggled.connect(
            lambda enabled: self.set_legend(
                enabled,
                self._scene_settings.legend_position,
            )
        )
        position_menu = menu.addMenu("Legend position")
        position_menu.setEnabled(
            self._scene_settings.legend_enabled
        )
        legend_action.toggled.connect(position_menu.setEnabled)
        position_group = QActionGroup(position_menu)
        position_group.setExclusive(True)
        for value in LEGEND_POSITIONS:
            action = position_menu.addAction(
                value.replace("-", " ").title()
            )
            action.setCheckable(True)
            action.setChecked(
                value == self._scene_settings.legend_position
            )
            action.triggered.connect(
                lambda checked, selected=value: (
                    self.set_legend(True, selected)
                    if checked
                    else None
                )
            )
            position_group.addAction(action)
        menu.addSeparator()
        save_action = menu.addAction("Save screenshot...")
        save_action.triggered.connect(self._choose_3d_screenshot_path)
        menu.exec(self.gl_plot.mapToGlobal(position))

    def _choose_3d_screenshot_path(self) -> None:
        output_dir = Path(
            os.environ.get(
                "TUM_BAG_GUI_SCREENSHOT_DIR",
                str(Path.cwd() / "screenshots"),
            )
        ).expanduser()
        default_name = (
            "point_cloud_"
            f"{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
        )
        filename, _selected_filter = QFileDialog.getSaveFileName(
            self,
            "Save 3D screenshot",
            str(output_dir / default_name),
            "PNG image (*.png)",
        )
        if not filename:
            return
        try:
            self.save_3d_screenshot(filename)
        except Exception as exc:
            QMessageBox.critical(
                self,
                "Screenshot failed",
                str(exc),
            )

    def save_3d_screenshot(self, path: str | Path) -> Path:
        output_path = Path(path).expanduser()
        if output_path.suffix.lower() != ".png":
            output_path = output_path.with_suffix(".png")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        width, height = self.recording_frame_size()
        image = self.capture_3d_image(width, height)
        if not image.save(str(output_path), "PNG"):
            raise RuntimeError(
                f"Unable to save 3D screenshot: {output_path}"
            )
        resolved = output_path.resolve()
        self.screenshotSaved.emit(str(resolved))
        return resolved

    def legend_entries(self) -> tuple[LegendEntry, ...]:
        if (
            not self._scene_settings.legend_enabled
            or not self._is_3d_view(self.current_view)
        ):
            return ()
        entries = []
        has_gt = (
            self.show_full_gt.isChecked() and len(self._full_gt) > 0
            or self.show_gt_history.isChecked()
            and len(self._gt_history) > 0
            or self._gt_current is not None
        )
        has_estimation = (
            self.show_full_est.isChecked()
            and len(self._full_estimation) > 0
            or self.show_est_history.isChecked()
            and len(self._estimation_history) > 0
            or self._estimation_current is not None
        )
        if has_gt:
            entries.append(LegendEntry("GT", self._colors["gt"]))
        if has_estimation:
            entries.append(
                LegendEntry(
                    "EST",
                    self._colors["estimation"],
                )
            )
        if self.show_corner.isChecked() and len(self._map_corner) > 0:
            entries.append(
                LegendEntry("Corner", self._colors["corner"])
            )
        if self.show_surf.isChecked() and len(self._map_surf) > 0:
            entries.append(
                LegendEntry("Surf", self._colors["surf"])
            )
        if (
            self.show_lio_trajectory.isChecked()
            and len(self._lio_trajectory) > 0
        ):
            entries.append(LegendEntry("LIO", "#ffd166"))
        if (
            self.show_error.isChecked()
            and self._gt_current is not None
            and self._estimation_current is not None
        ):
            entries.append(LegendEntry("Error", "#ff5d5d"))
        return tuple(entries)

    def set_legend(self, enabled: bool, position: str) -> None:
        if position not in LEGEND_POSITIONS:
            raise ValueError(
                f"Unsupported legend position: {position}"
            )
        self.set_scene_settings(
            replace(
                self._scene_settings,
                legend_enabled=bool(enabled),
                legend_position=position,
            )
        )

    def legend_rect_for_image(
        self,
        width: int,
        height: int,
    ) -> QRect:
        return legend_rect(
            QRect(0, 0, int(width), int(height)),
            self.legend_entries(),
            self._scene_settings.legend_position,
            self._legend_image_scale(width, height),
        )

    def _paint_legend_on_image(self, image: QImage) -> None:
        entries = self.legend_entries()
        if not entries:
            return
        painter = QPainter(image)
        try:
            paint_legend(
                painter,
                image.rect(),
                entries,
                self._scene_settings.legend_position,
                self._legend_image_scale(
                    image.width(),
                    image.height(),
                ),
            )
        finally:
            painter.end()

    def _legend_image_scale(
        self,
        width: int,
        height: int,
    ) -> float:
        return max(
            0.5,
            min(
                float(width) / max(1, self.gl_plot.width()),
                float(height) / max(1, self.gl_plot.height()),
            ),
        )

    def _update_legend(self) -> None:
        self.legend_overlay.set_legend(
            self.legend_entries(),
            self._scene_settings.legend_position,
        )

    def camera_snapshot(self) -> dict:
        center = self.gl_plot.opts["center"]
        return {
            "view": self.current_view,
            "center": [center.x(), center.y(), center.z()],
            "distance": float(self.gl_plot.opts["distance"]),
            "elevation": float(self.gl_plot.opts["elevation"]),
            "azimuth": float(self.gl_plot.opts["azimuth"]),
            "fov": float(self.gl_plot.opts["fov"]),
        }

    def appearance_snapshot(self) -> dict:
        scene = self._scene_settings
        return {
            "colors": dict(self._colors),
            "line_widths": dict(self._line_widths),
            "line_styles": {
                "gt": self.line_style_value("gt"),
                "estimation": self.line_style_value("estimation"),
            },
            "point_size": float(self.map_point_size.value()),
            "display_frame": self.display_frame_value(),
            "map_quality": self.map_quality_value(),
            "visibility": {
                "full_gt": self.show_full_gt.isChecked(),
                "full_estimation": self.show_full_est.isChecked(),
                "gt_history": self.show_gt_history.isChecked(),
                "estimation_history": self.show_est_history.isChecked(),
                "error": self.show_error.isChecked(),
                "corner": self.show_corner.isChecked(),
                "surf": self.show_surf.isChecked(),
                "lio_trajectory": self.show_lio_trajectory.isChecked(),
            },
            "scene": {
                "background_color": scene.background_color,
                "grid_color": scene.grid_color,
                "grid_alpha": scene.grid_alpha,
                "grid_spacing": scene.grid_spacing,
                "grid_plane": scene.grid_plane,
                "grid_offset": scene.grid_offset,
                "legend_enabled": scene.legend_enabled,
                "legend_position": scene.legend_position,
            },
        }

    def refresh_opengl_context(self) -> None:
        camera = self.camera_snapshot()
        self._apply_scene_settings()
        self._apply_appearance()
        self._refresh_3d()
        self._set_cloud_chunks(
            self._corner_chunks,
            self._map_corner,
            self._gl_color("corner", 0.9),
            0,
        )
        self._set_cloud_chunks(
            self._surf_chunks,
            self._map_surf,
            self._gl_color("surf", 0.65),
            0,
        )
        self._apply_visibility()
        self.restore_camera_snapshot(camera)

    def restore_camera_snapshot(self, camera: dict) -> None:
        self._programmatic_camera_update = True
        try:
            self.gl_plot.setCameraPosition(
                pos=QVector3D(*camera["center"]),
                distance=camera["distance"],
                elevation=camera["elevation"],
                azimuth=camera["azimuth"],
            )
            self.gl_plot.opts["fov"] = camera["fov"]
            self.gl_plot.update()
        finally:
            self._programmatic_camera_update = False

    def begin_recording_lock(self, camera_mode: str = "fixed") -> dict:
        if camera_mode not in {"fixed", "follow-estimation", "follow-gt"}:
            raise ValueError(f"Unsupported recording camera mode: {camera_mode}")
        controls = self._recording_control_widgets()
        state = {
            "follow": self.follow.isChecked(),
            "follow_target": self.follow_target_value(),
            "auto_range": self.auto_range.isChecked(),
            "camera": self.camera_snapshot(),
            "enabled": [widget.isEnabled() for widget in controls],
        }
        self.auto_range.setChecked(False)
        if camera_mode == "fixed":
            self.follow.setChecked(False)
        else:
            target = (
                "estimation"
                if camera_mode == "follow-estimation"
                else "gt"
            )
            self.set_follow(True, target)
        for widget in controls:
            widget.setEnabled(False)
        self._recording_locked = True
        return state

    def end_recording_lock(self, state: dict) -> None:
        self._recording_locked = False
        for widget, enabled in zip(
            self._recording_control_widgets(),
            state["enabled"],
        ):
            widget.setEnabled(enabled)
        self.follow.blockSignals(True)
        self.follow_target.blockSignals(True)
        self.auto_range.blockSignals(True)
        self.follow_target.setCurrentIndex(
            self.follow_target.findData(state["follow_target"])
        )
        self.follow.setChecked(bool(state["follow"]))
        self.auto_range.setChecked(bool(state["auto_range"]))
        self.follow.blockSignals(False)
        self.follow_target.blockSignals(False)
        self.auto_range.blockSignals(False)
        self.restore_camera_snapshot(state["camera"])

    def _recording_control_widgets(self) -> tuple[QWidget, ...]:
        return (
            self.view_selector,
            self.follow,
            self.follow_target,
            self.display_frame,
            self.show_full_gt,
            self.show_full_est,
            self.show_gt_history,
            self.show_est_history,
            self.show_error,
            self.auto_range,
            self.gt_color_button,
            self.gt_line_style,
            self.gt_line_width,
            self.estimation_color_button,
            self.estimation_line_style,
            self.estimation_line_width,
            self.show_corner,
            self.show_surf,
            self.show_lio_trajectory,
            self.corner_color_button,
            self.surf_color_button,
            self.map_quality,
            self.map_point_size,
            self.scene_settings_button,
            self.use_as_est_button,
        )

    def eventFilter(self, watched, event) -> bool:
        if self._recording_locked and watched in {
            self.plot.viewport(),
            self.gl_plot,
        }:
            if event.type() in {
                QEvent.Type.Wheel,
                QEvent.Type.MouseMove,
                QEvent.Type.MouseButtonPress,
                QEvent.Type.MouseButtonRelease,
            }:
                return True
        if watched in {self.plot.viewport(), self.gl_plot} and not self._programmatic_camera_update:
            event_type = event.type()
            manual = event_type == QEvent.Type.Wheel
            if event_type == QEvent.Type.MouseMove:
                manual = bool(event.buttons())
            elif event_type == QEvent.Type.MouseButtonPress:
                manual = True
            if manual and self.follow.isChecked():
                self.follow.setChecked(False)
        return super().eventFilter(watched, event)

    def _line_3d(self, color, width: float):
        item = gl.GLLinePlotItem(
            pos=np.empty((0, 3), dtype=np.float32),
            color=color,
            width=width,
            antialias=True,
            mode="line_strip",
        )
        self.gl_plot.addItem(item)
        return item

    def _color_button(self, name: str, layout: QHBoxLayout) -> QPushButton:
        button = QPushButton()
        button.setFixedSize(26, 22)
        button.setToolTip(f"Choose {name} color")
        button.clicked.connect(lambda: self._choose_color(name))
        setattr(self, f"{name}_color_button", button)
        self._update_color_button(name)
        layout.addWidget(button)
        return button

    @staticmethod
    def _line_style_selector(layout: QHBoxLayout) -> QComboBox:
        selector = QComboBox()
        selector.addItem("Solid", Qt.PenStyle.SolidLine)
        selector.addItem("Dash", Qt.PenStyle.DashLine)
        selector.addItem("Dot", Qt.PenStyle.DotLine)
        selector.addItem("Dash dot", Qt.PenStyle.DashDotLine)
        selector.setToolTip("2D trajectory line style; OpenGL 3D remains solid")
        layout.addWidget(selector)
        return selector

    @staticmethod
    def _line_width_selector(layout: QHBoxLayout) -> QDoubleSpinBox:
        selector = QDoubleSpinBox()
        selector.setRange(1.0, 12.0)
        selector.setValue(1.0)
        selector.setSingleStep(0.5)
        selector.setDecimals(1)
        selector.setSuffix(" px")
        selector.setToolTip(
            "GT/EST full trajectory width in both 2D and 3D views; "
            "the active playback history is 2 px thicker"
        )
        layout.addWidget(selector)
        return selector

    def _choose_color(self, name: str) -> None:
        color = QColorDialog.getColor(QColor(self._colors[name]), self, f"Select {name} color")
        if color.isValid():
            self.set_color(name, color.name())

    def set_color(self, name: str, value: str) -> None:
        if name not in self._colors or not QColor(value).isValid():
            raise ValueError(f"Invalid appearance color: {name}={value}")
        self._colors[name] = QColor(value).name()
        self._update_color_button(name)
        self._apply_appearance()
        self.appearanceChanged.emit()

    def color_value(self, name: str) -> str:
        return self._colors[name]

    def _update_color_button(self, name: str) -> None:
        button = getattr(self, f"{name}_color_button", None)
        if button is not None:
            button.setStyleSheet(f"background-color: {self._colors[name]}; border: 1px solid #555;")

    def _gl_color(self, name: str, alpha: float = 1.0) -> tuple[float, float, float, float]:
        color = QColor(self._colors[name])
        return (color.redF(), color.greenF(), color.blueF(), alpha)

    def line_style_value(self, name: str) -> str:
        selector = self.gt_line_style if name == "gt" else self.estimation_line_style
        return selector.currentText().lower().replace(" ", "-")

    def set_line_style(self, name: str, value: str) -> None:
        selector = self.gt_line_style if name == "gt" else self.estimation_line_style
        index = selector.findText(value.replace("-", " ").title())
        if index < 0:
            raise ValueError(f"Invalid trajectory line style: {value}")
        selector.setCurrentIndex(index)

    def line_width_value(self, name: str) -> float:
        if name not in self._line_widths:
            raise ValueError(f"Unknown trajectory: {name}")
        return self._line_widths[name]

    def set_line_width(self, name: str, value: float) -> None:
        if name not in self._line_widths or not 1.0 <= float(value) <= 12.0:
            raise ValueError(f"Invalid trajectory line width: {name}={value}")
        selector = self.gt_line_width if name == "gt" else self.estimation_line_width
        selector.setValue(float(value))

    def _line_width_changed(self) -> None:
        self._line_widths["gt"] = self.gt_line_width.value()
        self._line_widths["estimation"] = self.estimation_line_width.value()
        self._apply_appearance()
        self.appearanceChanged.emit()

    def scene_settings(self) -> SceneSettings:
        return self._scene_settings

    def set_scene_settings(self, settings: SceneSettings) -> None:
        if (
            not QColor(settings.background_color).isValid()
            or not QColor(settings.grid_color).isValid()
            or not 0.0 <= settings.grid_alpha <= 1.0
            or (settings.grid_spacing is not None and settings.grid_spacing <= 0.0)
            or settings.grid_plane not in {"xy", "xz", "yz"}
            or settings.legend_position not in LEGEND_POSITIONS
        ):
            raise ValueError("Invalid 3D scene settings")
        self._scene_settings = settings
        self._apply_scene_settings()
        self.sceneSettingsChanged.emit()

    def _open_scene_settings(self) -> None:
        dialog = SceneSettingsDialog(self._scene_settings, self)
        if dialog.exec():
            self.set_scene_settings(dialog.settings())

    def _apply_scene_settings(self) -> None:
        self.gl_plot.setBackgroundColor(self._scene_settings.background_color)
        color = QColor(self._scene_settings.grid_color)
        color.setAlphaF(self._scene_settings.grid_alpha)
        self.gl_grid.setColor(color)
        bounds = self._scene_bounds()
        self._update_grid_geometry(*(bounds or (None, None)))
        self._update_legend()

    def _apply_appearance(self) -> None:
        for name, full_item, history_item, full_3d, history_3d, current_3d, current_2d in (
            ("gt", self.full_gt_item, self.gt_history_item, self.full_gt_3d, self.gt_history_3d, self.gt_current_3d, self.gt_current_item),
            ("estimation", self.full_est_item, self.est_history_item, self.full_est_3d, self.est_history_3d, self.est_current_3d, self.est_current_item),
        ):
            style = self.gt_line_style.currentData() if name == "gt" else self.estimation_line_style.currentData()
            width = self._line_widths[name]
            full_item.setPen(pg.mkPen(self._colors[name], width=width, style=style))
            history_width = width + 2.0
            history_item.setPen(pg.mkPen(self._colors[name], width=history_width, style=style))
            full_3d.setData(color=self._gl_color(name, 0.55), width=width)
            history_3d.setData(color=self._gl_color(name), width=history_width)
            full_width_3d = (
                self.full_gt_width_3d if name == "gt" else self.full_est_width_3d
            )
            history_width_3d = (
                self.gt_history_width_3d
                if name == "gt"
                else self.est_history_width_3d
            )
            full_width_3d.setData(color=self._gl_color(name, 0.55), size=width)
            history_width_3d.setData(color=self._gl_color(name), size=history_width)
            current_3d.setData(color=self._gl_color(name))
            current_2d.setSymbolBrush(self._colors[name])
        for item in self._corner_chunks:
            item.setData(color=self._gl_color("corner", 0.9))
        for item in self._surf_chunks:
            item.setData(color=self._gl_color("surf", 0.65))
        self._update_legend()

    def _scatter_3d(self, color, size: float):
        item = gl.GLScatterPlotItem(
            pos=np.empty((0, 3), dtype=np.float32),
            color=color,
            size=size,
            pxMode=True,
        )
        self.gl_plot.addItem(item)
        return item

    @staticmethod
    def _toggle(text: str, checked: bool, layout: QHBoxLayout) -> QCheckBox:
        box = QCheckBox(text)
        box.setChecked(checked)
        layout.addWidget(box)
        return box

    @staticmethod
    def _positions(value: np.ndarray | None) -> np.ndarray:
        if value is None or len(value) == 0:
            return np.empty((0, 3), dtype=np.float64)
        positions = np.asarray(value, dtype=np.float64)
        if positions.ndim != 2 or positions.shape[1] != 3:
            raise ValueError("Trajectory positions must have shape (N, 3)")
        return positions

    def _project(self, positions: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        if len(positions) == 0:
            return np.empty(0), np.empty(0)
        positions = self._display_positions(positions)
        horizontal, vertical, _, _ = VIEW_AXES[self.current_view]
        return positions[:, horizontal], positions[:, vertical]

    def display_frame_value(self) -> str:
        return str(self.display_frame.currentData())

    def set_display_frame(self, value: str) -> None:
        if value not in DISPLAY_FRAMES:
            raise ValueError(f"Unsupported display frame: {value}")
        index = self.display_frame.findData(value)
        if self.display_frame.currentIndex() == index:
            return
        self.display_frame.setCurrentIndex(index)

    def _display_positions(self, positions: np.ndarray) -> np.ndarray:
        values = np.asarray(positions)
        if len(values) == 0 or self.display_frame_value() == "native":
            return values
        transformed = np.empty_like(values)
        transformed[:, 0] = values[:, 1]
        transformed[:, 1] = values[:, 0]
        transformed[:, 2] = -values[:, 2]
        return transformed

    def _display_frame_changed(self, _index: int) -> None:
        self._refresh_2d()
        self._refresh_3d()
        self._set_cloud_chunks(
            self._corner_chunks,
            self._map_corner,
            self._gl_color("corner", 0.9),
            0,
        )
        self._set_cloud_chunks(
            self._surf_chunks,
            self._map_surf,
            self._gl_color("surf", 0.65),
            0,
        )
        if self.auto_range.isChecked():
            if self._is_3d_view(self.current_view):
                self._auto_range_3d()
            else:
                self.plot.enableAutoRange()

    def set_view(self, view: str) -> None:
        view = view.lower()
        if view not in TRAJECTORY_VIEWS:
            raise ValueError(f"Unsupported trajectory view: {view}")
        self.current_view = view
        expected_index = self.view_selector.findData(view)
        if self.view_selector.currentIndex() != expected_index:
            self.view_selector.blockSignals(True)
            self.view_selector.setCurrentIndex(expected_index)
            self.view_selector.blockSignals(False)
        self.view_stack.setCurrentIndex(1 if self._is_3d_view(view) else 0)
        if not self._is_3d_view(view):
            _, _, horizontal_label, vertical_label = VIEW_AXES[view]
            self.plot.setLabel("bottom", horizontal_label, units="m")
            self.plot.setLabel("left", vertical_label, units="m")
            self._refresh_2d()
            if self.auto_range.isChecked():
                self.plot.enableAutoRange()
        else:
            self._refresh_3d()
            self._apply_3d_preset()
            if self.auto_range.isChecked():
                self._auto_range_3d()
        self._apply_visibility()
        self.viewChanged.emit(view)

    def set_full_trajectories(self, gt: np.ndarray | None, estimation: np.ndarray | None) -> None:
        self._full_gt = self._positions(gt)
        self._full_estimation = self._positions(estimation)
        self._reference = self._full_gt if len(self._full_gt) else self._full_estimation
        self._refresh_2d()
        self._refresh_3d()
        if self.auto_range.isChecked():
            if self._is_3d_view(self.current_view):
                self._auto_range_3d()
            else:
                self.plot.enableAutoRange()
        self._update_legend()

    def set_frame(
        self,
        gt_history: np.ndarray,
        est_history: np.ndarray,
        gt_current: np.ndarray | None,
        est_current: np.ndarray | None,
    ) -> None:
        self._gt_history = self._positions(gt_history)
        self._estimation_history = self._positions(est_history)
        self._gt_current = None if gt_current is None else np.asarray(gt_current, dtype=np.float64)
        self._estimation_current = None if est_current is None else np.asarray(est_current, dtype=np.float64)
        if self._is_3d_view(self.current_view):
            self._refresh_3d()
        else:
            self._refresh_2d()
        self._apply_follow()
        self._update_legend()

    def follow_enabled(self) -> bool:
        return self.follow.isChecked()

    def follow_target_value(self) -> str:
        return str(self.follow_target.currentData())

    def set_follow(self, enabled: bool, target: str = "estimation") -> None:
        index = self.follow_target.findData(target)
        if index < 0:
            raise ValueError(f"Unsupported follow target: {target}")
        self.follow_target.setCurrentIndex(index)
        self.follow.setChecked(enabled)

    def _follow_toggled(self, enabled: bool) -> None:
        if enabled:
            self._apply_follow()

    def _apply_follow(self) -> None:
        if not self.follow.isChecked():
            return
        target = self._estimation_current if self.follow_target_value() == "estimation" else self._gt_current
        if target is not None:
            self._follow_last_position = self._display_positions(
                np.asarray(target, dtype=np.float64).reshape(1, 3)
            )[0]
        if self._follow_last_position is None:
            return
        if self._is_3d_view(self.current_view):
            self._programmatic_camera_update = True
            try:
                kwargs = {"pos": QVector3D(*map(float, self._follow_last_position))}
                if self.current_view == "top":
                    kwargs.update(elevation=90, azimuth=0)
                elif self.current_view == "third":
                    kwargs.update(elevation=25, azimuth=45)
                self.gl_plot.setCameraPosition(**kwargs)
            finally:
                self._programmatic_camera_update = False
            return
        horizontal, vertical, _, _ = VIEW_AXES[self.current_view]
        view_box = self.plot.getViewBox()
        x_range, y_range = view_box.viewRange()
        center_x = (x_range[0] + x_range[1]) * 0.5
        center_y = (y_range[0] + y_range[1]) * 0.5
        delta_x = self._follow_last_position[horizontal] - center_x
        delta_y = self._follow_last_position[vertical] - center_y
        self._programmatic_camera_update = True
        try:
            view_box.setRange(
                xRange=(x_range[0] + delta_x, x_range[1] + delta_x),
                yRange=(y_range[0] + delta_y, y_range[1] + delta_y),
                padding=0,
            )
        finally:
            self._programmatic_camera_update = False

    def _apply_3d_preset(self) -> None:
        if self.current_view not in {"top", "third"}:
            return
        self._programmatic_camera_update = True
        try:
            if self.current_view == "top":
                self.gl_plot.setCameraPosition(elevation=90, azimuth=0)
            else:
                self.gl_plot.setCameraPosition(elevation=25, azimuth=45)
        finally:
            self._programmatic_camera_update = False

    def _refresh_2d(self) -> None:
        if self._is_3d_view(self.current_view):
            return
        self.full_gt_item.setData(*self._project(self._full_gt))
        self.full_est_item.setData(*self._project(self._full_estimation))
        self.gt_history_item.setData(*self._project(self._gt_history))
        self.est_history_item.setData(*self._project(self._estimation_history))
        if len(self._reference):
            start_x, start_y = self._project(self._reference[:1])
            end_x, end_y = self._project(self._reference[-1:])
            self.start_item.setData(start_x, start_y)
            self.end_item.setData(end_x, end_y)
        else:
            self.start_item.setData([], [])
            self.end_item.setData([], [])
        self._set_current_2d(self.gt_current_item, self._gt_current)
        self._set_current_2d(self.est_current_item, self._estimation_current)
        if self._gt_current is not None and self._estimation_current is not None:
            points = np.vstack((self._gt_current, self._estimation_current))
            self.error_item.setData(*self._project(points))
        else:
            self.error_item.setData([], [])

    def _set_current_2d(self, item, position: np.ndarray | None) -> None:
        if position is None:
            item.setData([], [])
            return
        position = self._display_positions(np.asarray(position).reshape(1, 3))[0]
        horizontal, vertical, _, _ = VIEW_AXES[self.current_view]
        item.setData([position[horizontal]], [position[vertical]])

    def _refresh_3d(self) -> None:
        self.full_gt_3d.setData(
            pos=self._display_positions(self._full_gt).astype(np.float32, copy=False)
        )
        self.full_gt_width_3d.setData(
            pos=self._display_positions(self._full_gt).astype(np.float32, copy=False)
        )
        self.full_est_3d.setData(
            pos=self._display_positions(self._full_estimation).astype(
                np.float32, copy=False
            )
        )
        self.full_est_width_3d.setData(
            pos=self._display_positions(self._full_estimation).astype(
                np.float32, copy=False
            )
        )
        self.gt_history_3d.setData(
            pos=self._display_positions(self._gt_history).astype(
                np.float32, copy=False
            )
        )
        self.gt_history_width_3d.setData(
            pos=self._display_positions(self._gt_history).astype(
                np.float32, copy=False
            )
        )
        self.est_history_3d.setData(
            pos=self._display_positions(self._estimation_history).astype(
                np.float32, copy=False
            )
        )
        self.est_history_width_3d.setData(
            pos=self._display_positions(self._estimation_history).astype(
                np.float32, copy=False
            )
        )
        self.gt_current_3d.setData(pos=self._point_3d(self._gt_current))
        self.est_current_3d.setData(pos=self._point_3d(self._estimation_current))
        if len(self._reference):
            reference = self._display_positions(self._reference)
            self.start_3d.setData(pos=reference[:1].astype(np.float32, copy=False))
            self.end_3d.setData(pos=reference[-1:].astype(np.float32, copy=False))
        else:
            self.start_3d.setData(pos=np.empty((0, 3), dtype=np.float32))
            self.end_3d.setData(pos=np.empty((0, 3), dtype=np.float32))
        if self._gt_current is not None and self._estimation_current is not None:
            error_points = self._display_positions(
                np.vstack((self._gt_current, self._estimation_current))
            ).astype(np.float32)
        else:
            error_points = np.empty((0, 3), dtype=np.float32)
        self.error_3d.setData(pos=error_points)
        displayed_lio = self._display_positions(self._lio_trajectory)
        self.lio_trajectory_3d.setData(pos=displayed_lio)
        self.lio_current_3d.setData(
            pos=(
                displayed_lio[-1:]
                if len(displayed_lio)
                else np.empty((0, 3), dtype=np.float32)
            )
        )

    def set_map_snapshot(
        self,
        corner: np.ndarray | None,
        surf: np.ndarray | None,
        trajectory: np.ndarray | None,
        keyframe_index: int | None = None,
        voxel_size: float | None = None,
    ) -> None:
        next_corner = self._positions(corner).astype(np.float32, copy=False)
        next_surf = self._positions(surf).astype(np.float32, copy=False)
        next_keyframe = (
            self._map_keyframe_index
            if keyframe_index is None
            else int(keyframe_index)
        )
        next_voxel = (
            self._map_voxel_size if voxel_size is None else float(voxel_size)
        )
        append_only = (
            next_keyframe >= self._map_keyframe_index
            and next_voxel == self._map_voxel_size
            and len(next_corner) >= len(self._map_corner)
            and len(next_surf) >= len(self._map_surf)
        )
        corner_update_from = len(self._map_corner) if append_only else 0
        surf_update_from = len(self._map_surf) if append_only else 0
        self._map_corner = next_corner
        self._map_surf = next_surf
        self._lio_trajectory = self._positions(trajectory).astype(np.float32, copy=False)
        self._map_keyframe_index = next_keyframe
        self._map_voxel_size = next_voxel
        self._set_cloud_chunks(
            self._corner_chunks,
            self._map_corner,
            self._gl_color("corner", 0.9),
            corner_update_from,
        )
        self._set_cloud_chunks(
            self._surf_chunks,
            self._map_surf,
            self._gl_color("surf", 0.65),
            surf_update_from,
        )
        self.use_as_est_button.setEnabled(len(self._lio_trajectory) > 0)
        self._refresh_3d()
        self._apply_visibility()
        if self._is_3d_view(self.current_view) and self.auto_range.isChecked():
            self._auto_range_3d()

    def clear_map(self) -> None:
        self.set_map_snapshot(
            None,
            None,
            None,
            keyframe_index=-1,
            voxel_size=0.0,
        )

    def _set_cloud_chunks(
        self,
        items,
        points: np.ndarray,
        color,
        update_from: int,
    ) -> None:
        chunk_size = 100_000
        required = (len(points) + chunk_size - 1) // chunk_size
        while len(items) < required:
            item = self._scatter_3d(color, self.map_point_size.value())
            items.append(item)
        first_update = min(required, update_from // chunk_size)
        for index, item in enumerate(items):
            start = index * chunk_size
            stop = min(len(points), start + chunk_size)
            if index >= first_update:
                item.setData(
                    pos=(
                        self._display_positions(points[start:stop])
                        if start < len(points)
                        else np.empty((0, 3), dtype=np.float32)
                    ),
                    color=color,
                    size=self.map_point_size.value(),
                    pxMode=True,
                )
            item.setVisible(index < required)

    def _map_point_size_changed(self, value: float) -> None:
        for item in (*self._corner_chunks, *self._surf_chunks):
            item.setData(size=value)

    def map_quality_value(self) -> str:
        return str(self.map_quality.currentData())

    def _point_3d(self, position: np.ndarray | None) -> np.ndarray:
        if position is None:
            return np.empty((0, 3), dtype=np.float32)
        point = np.asarray(position, dtype=np.float32).reshape(1, 3)
        return self._display_positions(point)

    def _auto_range_changed(self, checked: bool) -> None:
        if not checked:
            return
        if self._is_3d_view(self.current_view):
            self._auto_range_3d()
        else:
            self.plot.enableAutoRange()

    def _auto_range_3d(self) -> None:
        bounds = self._scene_bounds()
        if bounds is None:
            self._update_grid_geometry()
            return
        minimum, maximum = bounds
        center = (minimum + maximum) * 0.5
        span = float(np.max(maximum - minimum))
        distance = max(5.0, span * 1.8)
        self._update_grid_geometry(minimum, maximum)
        self._programmatic_camera_update = True
        try:
            kwargs = {"pos": QVector3D(float(center[0]), float(center[1]), float(center[2])), "distance": distance}
            if self.current_view == "top":
                kwargs.update(elevation=90, azimuth=0)
            elif self.current_view == "third":
                kwargs.update(elevation=25, azimuth=45)
            self.gl_plot.setCameraPosition(**kwargs)
        finally:
            self._programmatic_camera_update = False

    def _scene_bounds(self) -> tuple[np.ndarray, np.ndarray] | None:
        arrays = (
            self._full_gt,
            self._full_estimation,
            self._lio_trajectory,
            self._map_corner,
            self._map_surf,
        )
        bounds = [self._display_bounds(points) for points in arrays if len(points)]
        if not bounds:
            return None
        minimum = np.min(np.vstack([value[0] for value in bounds]), axis=0)
        maximum = np.max(np.vstack([value[1] for value in bounds]), axis=0)
        return minimum, maximum

    def _update_grid_geometry(
        self,
        minimum: np.ndarray | None = None,
        maximum: np.ndarray | None = None,
    ) -> None:
        if minimum is None or maximum is None:
            minimum = np.asarray([-10.0, -10.0, -10.0])
            maximum = np.asarray([10.0, 10.0, 10.0])
        center = (minimum + maximum) * 0.5
        grid_size = max(10.0, float(np.max(maximum - minimum)) * 1.2)
        spacing = self._scene_settings.grid_spacing
        if spacing is None:
            spacing = max(0.1, 10.0 ** np.floor(np.log10(grid_size / 10.0)))
        self.gl_grid.resetTransform()
        self.gl_grid.setSize(grid_size, grid_size, 1)
        self.gl_grid.setSpacing(spacing, spacing, 1)
        plane = self._scene_settings.grid_plane
        if plane == "xz":
            self.gl_grid.rotate(90, 1, 0, 0)
            position = (center[0], minimum[1] + self._scene_settings.grid_offset, center[2])
        elif plane == "yz":
            self.gl_grid.rotate(90, 0, 1, 0)
            position = (minimum[0] + self._scene_settings.grid_offset, center[1], center[2])
        else:
            position = (center[0], center[1], minimum[2] + self._scene_settings.grid_offset)
        self.gl_grid.translate(*map(float, position))

    def _display_bounds(self, points: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        minimum = np.min(points, axis=0)
        maximum = np.max(points, axis=0)
        if self.display_frame_value() == "native":
            return minimum, maximum
        return (
            np.asarray([minimum[1], minimum[0], -maximum[2]]),
            np.asarray([maximum[1], maximum[0], -minimum[2]]),
        )

    def _apply_visibility(self) -> None:
        for item in (self.full_gt_item, self.full_gt_3d, self.full_gt_width_3d):
            item.setVisible(self.show_full_gt.isChecked())
        for item in (self.full_est_item, self.full_est_3d, self.full_est_width_3d):
            item.setVisible(self.show_full_est.isChecked())
        for item in (self.gt_history_item, self.gt_history_3d, self.gt_history_width_3d):
            item.setVisible(self.show_gt_history.isChecked())
        for item in (self.est_history_item, self.est_history_3d, self.est_history_width_3d):
            item.setVisible(self.show_est_history.isChecked())
        for item in (self.error_item, self.error_3d):
            item.setVisible(self.show_error.isChecked())
        for item in self._corner_chunks:
            item.setVisible(
                self._is_3d_view(self.current_view)
                and self.show_corner.isChecked()
                and len(item.pos) > 0
            )
        for item in self._surf_chunks:
            item.setVisible(
                self._is_3d_view(self.current_view)
                and self.show_surf.isChecked()
                and len(item.pos) > 0
            )
        self.lio_trajectory_3d.setVisible(
            self._is_3d_view(self.current_view) and self.show_lio_trajectory.isChecked()
        )
        self.lio_current_3d.setVisible(
            self._is_3d_view(self.current_view) and self.show_lio_trajectory.isChecked()
        )
        self._update_legend()
