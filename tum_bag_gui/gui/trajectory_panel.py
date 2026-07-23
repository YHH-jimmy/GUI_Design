import numpy as np
import pyqtgraph as pg
import pyqtgraph.opengl as gl
from PySide6.QtCore import Signal
from PySide6.QtGui import QVector3D
from PySide6.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QLabel, QStackedWidget, QVBoxLayout, QWidget


VIEW_AXES = {
    "xy": (0, 1, "X", "Y"),
    "xz": (0, 2, "X", "Z"),
    "yz": (1, 2, "Y", "Z"),
}
TRAJECTORY_VIEWS = ("xy", "xz", "yz", "xyz")


class TrajectoryPanel(QWidget):
    viewChanged = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._full_gt = np.empty((0, 3), dtype=np.float64)
        self._full_estimation = np.empty((0, 3), dtype=np.float64)
        self._gt_history = np.empty((0, 3), dtype=np.float64)
        self._estimation_history = np.empty((0, 3), dtype=np.float64)
        self._gt_current: np.ndarray | None = None
        self._estimation_current: np.ndarray | None = None
        self._reference = np.empty((0, 3), dtype=np.float64)
        self.current_view = "xy"

        controls = QHBoxLayout()
        controls.addWidget(QLabel("View"))
        self.view_selector = QComboBox()
        self.view_selector.addItems([view.upper() for view in TRAJECTORY_VIEWS])
        self.view_selector.setToolTip("Select a 2D projection or interactive 3D trajectory view")
        self.view_selector.currentTextChanged.connect(lambda text: self.set_view(text.lower()))
        controls.addWidget(self.view_selector)
        self.show_full_gt = self._toggle("Full GT", True, controls)
        self.show_full_est = self._toggle("Full EST", True, controls)
        self.show_gt_history = self._toggle("GT history", True, controls)
        self.show_est_history = self._toggle("EST history", True, controls)
        self.show_error = self._toggle("Error line", True, controls)
        self.auto_range = self._toggle("Auto range", True, controls)
        controls.addStretch(1)

        self.plot = pg.PlotWidget(background="#171a1f")
        self.plot.setAspectLocked(True)
        self.plot.showGrid(x=True, y=True, alpha=0.25)
        self.plot.addLegend(offset=(10, 10))
        self.full_gt_item = self.plot.plot(pen=pg.mkPen("#35c46a", width=1), name="GT full")
        self.full_est_item = self.plot.plot(pen=pg.mkPen("#4aa3ff", width=1), name="EST full")
        self.gt_history_item = self.plot.plot(pen=pg.mkPen("#8cffac", width=3), name="GT history")
        self.est_history_item = self.plot.plot(pen=pg.mkPen("#82c4ff", width=3), name="EST history")
        self.gt_current_item = self.plot.plot(
            pen=None, symbol="o", symbolBrush="#35c46a", symbolPen="#ffffff", symbolSize=10
        )
        self.est_current_item = self.plot.plot(
            pen=None, symbol="o", symbolBrush="#4aa3ff", symbolPen="#ffffff", symbolSize=10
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
        self.gl_grid = gl.GLGridItem()
        self.gl_grid.setSize(20, 20, 1)
        self.gl_grid.setSpacing(1, 1, 1)
        self.gl_axis = gl.GLAxisItem()
        self.gl_axis.setSize(5, 5, 5)
        self.gl_plot.addItem(self.gl_grid)
        self.gl_plot.addItem(self.gl_axis)
        self.full_gt_3d = self._line_3d((0.21, 0.77, 0.42, 0.55), 1)
        self.full_est_3d = self._line_3d((0.29, 0.64, 1.0, 0.55), 1)
        self.gt_history_3d = self._line_3d((0.55, 1.0, 0.67, 1.0), 3)
        self.est_history_3d = self._line_3d((0.51, 0.77, 1.0, 1.0), 3)
        self.error_3d = self._line_3d((1.0, 0.36, 0.36, 1.0), 2)
        self.gt_current_3d = self._scatter_3d((0.21, 0.77, 0.42, 1.0), 10)
        self.est_current_3d = self._scatter_3d((0.29, 0.64, 1.0, 1.0), 10)
        self.start_3d = self._scatter_3d((1.0, 0.82, 0.4, 1.0), 11)
        self.end_3d = self._scatter_3d((0.94, 0.28, 0.44, 1.0), 9)

        self.view_stack = QStackedWidget()
        self.view_stack.addWidget(self.plot)
        self.view_stack.addWidget(self.gl_plot)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(controls)
        layout.addWidget(self.view_stack, 1)

        for toggle in (
            self.show_full_gt,
            self.show_full_est,
            self.show_gt_history,
            self.show_est_history,
            self.show_error,
        ):
            toggle.toggled.connect(self._apply_visibility)
        self.auto_range.toggled.connect(self._auto_range_changed)
        self.set_view("xy")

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
        horizontal, vertical, _, _ = VIEW_AXES[self.current_view]
        return positions[:, horizontal], positions[:, vertical]

    def set_view(self, view: str) -> None:
        view = view.lower()
        if view not in TRAJECTORY_VIEWS:
            raise ValueError(f"Unsupported trajectory view: {view}")
        self.current_view = view
        expected_text = view.upper()
        if self.view_selector.currentText() != expected_text:
            self.view_selector.blockSignals(True)
            self.view_selector.setCurrentText(expected_text)
            self.view_selector.blockSignals(False)
        self.view_stack.setCurrentIndex(1 if view == "xyz" else 0)
        if view != "xyz":
            _, _, horizontal_label, vertical_label = VIEW_AXES[view]
            self.plot.setLabel("bottom", horizontal_label, units="m")
            self.plot.setLabel("left", vertical_label, units="m")
            self._refresh_2d()
            if self.auto_range.isChecked():
                self.plot.enableAutoRange()
        else:
            self._refresh_3d()
            if self.auto_range.isChecked():
                self._auto_range_3d()
        self.viewChanged.emit(view)

    def set_full_trajectories(self, gt: np.ndarray | None, estimation: np.ndarray | None) -> None:
        self._full_gt = self._positions(gt)
        self._full_estimation = self._positions(estimation)
        self._reference = self._full_gt if len(self._full_gt) else self._full_estimation
        self._refresh_2d()
        self._refresh_3d()
        if self.auto_range.isChecked():
            if self.current_view == "xyz":
                self._auto_range_3d()
            else:
                self.plot.enableAutoRange()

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
        if self.current_view == "xyz":
            self._refresh_3d()
        else:
            self._refresh_2d()

    def _refresh_2d(self) -> None:
        if self.current_view == "xyz":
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
        horizontal, vertical, _, _ = VIEW_AXES[self.current_view]
        item.setData([position[horizontal]], [position[vertical]])

    def _refresh_3d(self) -> None:
        self.full_gt_3d.setData(pos=self._full_gt.astype(np.float32, copy=False))
        self.full_est_3d.setData(pos=self._full_estimation.astype(np.float32, copy=False))
        self.gt_history_3d.setData(pos=self._gt_history.astype(np.float32, copy=False))
        self.est_history_3d.setData(pos=self._estimation_history.astype(np.float32, copy=False))
        self.gt_current_3d.setData(pos=self._point_3d(self._gt_current))
        self.est_current_3d.setData(pos=self._point_3d(self._estimation_current))
        if len(self._reference):
            self.start_3d.setData(pos=self._reference[:1].astype(np.float32, copy=False))
            self.end_3d.setData(pos=self._reference[-1:].astype(np.float32, copy=False))
        else:
            self.start_3d.setData(pos=np.empty((0, 3), dtype=np.float32))
            self.end_3d.setData(pos=np.empty((0, 3), dtype=np.float32))
        if self._gt_current is not None and self._estimation_current is not None:
            error_points = np.vstack((self._gt_current, self._estimation_current)).astype(np.float32)
        else:
            error_points = np.empty((0, 3), dtype=np.float32)
        self.error_3d.setData(pos=error_points)

    @staticmethod
    def _point_3d(position: np.ndarray | None) -> np.ndarray:
        if position is None:
            return np.empty((0, 3), dtype=np.float32)
        return np.asarray(position, dtype=np.float32).reshape(1, 3)

    def _auto_range_changed(self, checked: bool) -> None:
        if not checked:
            return
        if self.current_view == "xyz":
            self._auto_range_3d()
        else:
            self.plot.enableAutoRange()

    def _auto_range_3d(self) -> None:
        arrays = [points for points in (self._full_gt, self._full_estimation) if len(points)]
        if not arrays:
            return
        points = np.vstack(arrays)
        minimum = np.min(points, axis=0)
        maximum = np.max(points, axis=0)
        center = (minimum + maximum) * 0.5
        span = float(np.max(maximum - minimum))
        distance = max(5.0, span * 1.8)
        grid_size = max(10.0, span * 1.2)
        spacing = max(0.1, 10.0 ** np.floor(np.log10(grid_size / 10.0)))
        self.gl_grid.resetTransform()
        self.gl_grid.setSize(grid_size, grid_size, 1)
        self.gl_grid.setSpacing(spacing, spacing, 1)
        self.gl_grid.translate(float(center[0]), float(center[1]), float(minimum[2]))
        self.gl_plot.setCameraPosition(
            pos=QVector3D(float(center[0]), float(center[1]), float(center[2])),
            distance=distance,
            elevation=25,
            azimuth=45,
        )

    def _apply_visibility(self) -> None:
        for item in (self.full_gt_item, self.full_gt_3d):
            item.setVisible(self.show_full_gt.isChecked())
        for item in (self.full_est_item, self.full_est_3d):
            item.setVisible(self.show_full_est.isChecked())
        for item in (self.gt_history_item, self.gt_history_3d):
            item.setVisible(self.show_gt_history.isChecked())
        for item in (self.est_history_item, self.est_history_3d):
            item.setVisible(self.show_est_history.isChecked())
        for item in (self.error_item, self.error_3d):
            item.setVisible(self.show_error.isChecked())
