from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime
import os
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)

from tum_bag_gui.core.recording import (
    GIB,
    MIB,
    MemoryProbeResult,
    RecordingSettings,
    even_frame_size,
    estimate_recording_memory,
    probe_recording_memory,
)


def _size_text(byte_count: int) -> str:
    if byte_count >= GIB:
        return f"{byte_count / GIB:.2f} GiB"
    return f"{byte_count / MIB:.1f} MiB"


class RecordingDialog(QDialog):
    def __init__(
        self,
        width: int,
        height: int,
        current_index: int,
        parent=None,
        probe_function=probe_recording_memory,
    ):
        super().__init__(parent)
        self.setWindowTitle("Record 3D playback")
        self.setModal(True)
        self._width = width
        self._height = height
        self._probe_function = probe_function
        self._executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="recording-memory"
        )
        self._future: Future[MemoryProbeResult] | None = None
        self._future_generation = 0
        self._probe_generation = 0
        self._probe_passed = False

        default_dir = Path(
            os.environ.get(
                "TUM_BAG_GUI_RECORD_DIR",
                str(Path.cwd() / "record_video"),
            )
        ).expanduser()
        filename = f"tum_bag_gui_{datetime.now():%Y%m%d_%H%M%S}.mp4"
        self.output_path = QLineEdit(str(default_dir / filename))
        browse = QPushButton("Browse...")
        browse.clicked.connect(self._browse_output)
        output_row = QHBoxLayout()
        output_row.addWidget(self.output_path, 1)
        output_row.addWidget(browse)

        self.range_mode = QComboBox()
        self.range_mode.addItem("Full timeline", "full")
        self.range_mode.addItem(
            f"Current frame ({current_index + 1}) to end",
            "current-to-end",
        )
        self.fps = QDoubleSpinBox()
        self.fps.setRange(1.0, 240.0)
        self.fps.setDecimals(2)
        self.fps.setValue(30.0)
        self.fps.setSuffix(" FPS")
        self.speed = QDoubleSpinBox()
        self.speed.setRange(0.01, 1000.0)
        self.speed.setDecimals(2)
        self.speed.setValue(1.0)
        self.speed.setSuffix("x")
        self.quality = QComboBox()
        self.quality.addItem("High (CRF 16)", "high")
        self.quality.addItem("Balanced (CRF 20)", "balanced")
        self.quality.addItem("Compact (CRF 26)", "compact")
        self.camera_mode = QComboBox()
        self.camera_mode.addItem("Fixed view", "fixed")
        self.camera_mode.addItem("Follow EST", "follow-estimation")
        self.camera_mode.addItem("Follow GT", "follow-gt")
        self.overlay = QCheckBox("Frame and timestamp")
        self.overlay.setChecked(True)

        estimate = estimate_recording_memory(width, height)
        self.resolution_label = QLabel(
            f"{width} x {height} (3D viewport)"
        )
        self.memory_summary = QLabel(
            f"Estimated recorder RAM: {_size_text(estimate.total_bytes)} "
            f"(3-frame queue: {_size_text(estimate.queue_bytes)})"
        )
        self.memory_result = QLabel("Memory check required")
        self.memory_result.setWordWrap(True)
        self.check_button = QPushButton("Check Memory")
        self.check_button.clicked.connect(self._start_memory_check)

        form = QFormLayout()
        form.addRow("Output", output_row)
        form.addRow("Range", self.range_mode)
        form.addRow("Resolution", self.resolution_label)
        form.addRow("Output FPS", self.fps)
        form.addRow("Playback speed", self.speed)
        form.addRow("Video quality", self.quality)
        form.addRow("Camera mode", self.camera_mode)
        form.addRow("Overlay", self.overlay)

        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.start_button = self.buttons.addButton(
            "Start recording", QDialogButtonBox.ButtonRole.AcceptRole
        )
        self.start_button.setEnabled(False)
        self.start_button.clicked.connect(self.accept)
        self.buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.memory_summary)
        layout.addWidget(self.memory_result)
        layout.addWidget(self.check_button)
        layout.addWidget(self.buttons)
        self.resize(620, self.sizeHint().height())

    def _browse_output(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Record 3D playback",
            self.output_path.text(),
            "MP4 video (*.mp4)",
        )
        if path:
            self.output_path.setText(
                path if path.lower().endswith(".mp4") else f"{path}.mp4"
            )

    def _start_memory_check(self) -> None:
        if self._future is not None:
            return
        self._probe_passed = False
        self.start_button.setEnabled(False)
        self.check_button.setEnabled(False)
        self.memory_result.setText("Allocating and touching recorder RAM...")
        estimate = estimate_recording_memory(self._width, self._height)
        self._future_generation = self._probe_generation
        self._future = self._executor.submit(self._probe_function, estimate)
        QTimer.singleShot(50, self._poll_memory_check)

    def _poll_memory_check(self) -> None:
        if self._future is None:
            return
        if not self._future.done():
            QTimer.singleShot(50, self._poll_memory_check)
            return
        future = self._future
        self._future = None
        self.check_button.setEnabled(True)
        if self._future_generation != self._probe_generation:
            self.memory_result.setText(
                "Viewport size changed; run Check Memory again"
            )
            return
        try:
            result = future.result()
        except Exception as exc:
            self.memory_result.setText(f"Unsafe: memory check failed: {exc}")
            return
        self._show_probe_result(result)

    def _show_probe_result(self, result: MemoryProbeResult) -> None:
        available = _size_text(result.before.available_bytes)
        self.memory_result.setText(
            f"{result.status.title()}: {result.message}. "
            f"Available before check: {available}."
        )
        self._probe_passed = (
            result.allocation_succeeded and result.status in {"safe", "warning"}
        )
        self.start_button.setEnabled(self._probe_passed)

    def set_frame_size(self, width: int, height: int) -> None:
        width, height = even_frame_size(width, height)
        if (width, height) == (self._width, self._height):
            return
        self._width = width
        self._height = height
        self._probe_generation += 1
        self._probe_passed = False
        self.start_button.setEnabled(False)
        estimate = estimate_recording_memory(width, height)
        self.resolution_label.setText(
            f"{width} x {height} (3D viewport)"
        )
        self.memory_summary.setText(
            f"Estimated recorder RAM: {_size_text(estimate.total_bytes)} "
            f"(3-frame queue: {_size_text(estimate.queue_bytes)})"
        )
        self.memory_result.setText(
            "Viewport size changed; run Check Memory again"
        )

    def settings(self) -> RecordingSettings:
        if not self._probe_passed:
            raise RuntimeError("Recording memory check has not passed")
        path = Path(self.output_path.text().strip()).expanduser()
        if path.suffix.lower() != ".mp4":
            path = path.with_suffix(".mp4")
        return RecordingSettings(
            output_path=path.resolve(),
            width=self._width,
            height=self._height,
            fps=self.fps.value(),
            playback_speed=self.speed.value(),
            range_mode=str(self.range_mode.currentData()),
            show_overlay=self.overlay.isChecked(),
            quality=str(self.quality.currentData()),
            camera_mode=str(self.camera_mode.currentData()),
        )

    def done(self, result: int) -> None:
        super().done(result)
        self._executor.shutdown(wait=False, cancel_futures=True)
