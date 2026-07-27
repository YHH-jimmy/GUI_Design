from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QSpinBox,
    QStyle,
    QVBoxLayout,
)


class TimelinePanel(QGroupBox):
    firstRequested = Signal()
    previousRequested = Signal()
    playPauseRequested = Signal()
    nextRequested = Signal()
    lastRequested = Signal()
    seekRequested = Signal(int)
    playbackSettingsChanged = Signal()
    previewScaleChanged = Signal(str)

    def __init__(self, parent=None):
        super().__init__("Playback", parent)
        self.frame_label = QLabel("Frame 0 / 0")
        self.time_label = QLabel("Time N/A")
        self.source_fps_label = QLabel("Source FPS: N/A")
        self.target_fps_label = QLabel("Target FPS: N/A")
        self.processing_fps_label = QLabel("Processing FPS: 0.0")
        self.actual_fps_label = self.processing_fps_label
        self.display_hz_label = QLabel("Display Hz: N/A")
        self.mode_label = QLabel("No bag loaded")
        info = QHBoxLayout()
        info.addWidget(self.frame_label)
        info.addWidget(self.time_label)
        info.addWidget(self.source_fps_label)
        info.addWidget(self.target_fps_label)
        info.addWidget(self.processing_fps_label)
        info.addWidget(self.display_hz_label)
        info.addStretch(1)
        info.addWidget(self.mode_label)

        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 0)
        self.slider.setTracking(False)
        self.slider.sliderReleased.connect(lambda: self.seekRequested.emit(self.slider.value()))

        controls = QHBoxLayout()
        icons = QStyle.StandardPixmap
        self.first_button = self._button(icons.SP_MediaSkipBackward, "First frame", self.firstRequested)
        self.previous_button = self._button(icons.SP_MediaSeekBackward, "Previous frame", self.previousRequested)
        self.play_button = self._button(icons.SP_MediaPlay, "Play", self.playPauseRequested)
        self.next_button = self._button(icons.SP_MediaSeekForward, "Next frame", self.nextRequested)
        self.last_button = self._button(icons.SP_MediaSkipForward, "Last frame", self.lastRequested)
        for button in (
            self.first_button,
            self.previous_button,
            self.play_button,
            self.next_button,
            self.last_button,
        ):
            controls.addWidget(button)
        controls.addStretch(1)
        controls.addWidget(QLabel("Mode"))
        self.playback_mode = QComboBox()
        self.playback_mode.addItem("Speed x", "speed")
        self.playback_mode.addItem("FPS limit", "fps")
        self.playback_mode.addItem("Max", "max")
        controls.addWidget(self.playback_mode)
        self.rate = QDoubleSpinBox()
        self.rate.setRange(0.01, 1000.0)
        self.rate.setDecimals(2)
        self.rate.setSingleStep(0.25)
        self.rate.setValue(1.0)
        self.rate.setSuffix("x")
        controls.addWidget(self.rate)
        self.fps_limit = QSpinBox()
        self.fps_limit.setRange(1, 1000)
        self.fps_limit.setValue(60)
        self.fps_limit.setSuffix(" FPS")
        controls.addWidget(self.fps_limit)
        self.frame_policy = QComboBox()
        self.frame_policy.addItem("Realtime skip", "realtime-skip")
        self.frame_policy.addItem("Every frame", "every-frame")
        controls.addWidget(self.frame_policy)
        controls.addWidget(QLabel("Preview"))
        self.preview_scale = QComboBox()
        self.preview_scale.addItem("Full", "full")
        self.preview_scale.addItem("1/2", "half")
        self.preview_scale.addItem("1/4", "quarter")
        controls.addWidget(self.preview_scale)
        self.loop = QCheckBox("Loop")
        controls.addWidget(self.loop)
        self.playback_mode.currentIndexChanged.connect(self._playback_mode_changed)
        self.rate.valueChanged.connect(lambda: self.playbackSettingsChanged.emit())
        self.fps_limit.valueChanged.connect(lambda: self.playbackSettingsChanged.emit())
        self.frame_policy.currentIndexChanged.connect(
            lambda: self.playbackSettingsChanged.emit()
        )
        self.preview_scale.currentIndexChanged.connect(
            lambda: self.previewScaleChanged.emit(self.preview_scale.currentData())
        )
        self._playback_mode_changed()

        layout = QVBoxLayout(self)
        layout.addLayout(info)
        layout.addWidget(self.slider)
        layout.addLayout(controls)
        self.set_frame_count(0, True)

    def _button(self, standard_icon, tooltip: str, signal: Signal) -> QPushButton:
        button = QPushButton()
        button.setIcon(self.style().standardIcon(standard_icon))
        button.setToolTip(tooltip)
        button.setFixedSize(36, 32)
        button.clicked.connect(signal)
        return button

    def set_playing(self, playing: bool) -> None:
        icon = QStyle.StandardPixmap.SP_MediaPause if playing else QStyle.StandardPixmap.SP_MediaPlay
        self.play_button.setIcon(self.style().standardIcon(icon))
        self.play_button.setToolTip("Pause" if playing else "Play")

    def set_frame_count(self, count: int, full_seek: bool) -> None:
        available = count > 0
        self.slider.setRange(0, max(0, count - 1))
        self.slider.setEnabled(available and full_seek)
        self.first_button.setEnabled(available)
        self.previous_button.setEnabled(available and full_seek)
        self.play_button.setEnabled(available)
        self.next_button.setEnabled(available)
        self.last_button.setEnabled(available and full_seek)
        self.mode_label.setText("Preloaded / full seek" if full_seek and available else "Streaming / limited seek" if available else "No bag loaded")
        self.frame_label.setText(f"Frame 0 / {count}")

    def update_frame(self, index: int, count: int, sync_time: float) -> None:
        self.slider.blockSignals(True)
        self.slider.setValue(index)
        self.slider.blockSignals(False)
        self.frame_label.setText(f"Frame {index + 1} / {count}")
        self.time_label.setText(f"Time {sync_time:.6f} s")

    def _playback_mode_changed(self) -> None:
        mode = self.playback_mode.currentData()
        self.rate.setVisible(mode == "speed")
        self.fps_limit.setVisible(mode == "fps")
        self.frame_policy.setEnabled(mode == "speed")
        self.playbackSettingsChanged.emit()

    def playback_mode_value(self) -> str:
        return str(self.playback_mode.currentData())

    def frame_policy_value(self) -> str:
        return str(self.frame_policy.currentData())

    def preview_scale_value(self) -> str:
        return str(self.preview_scale.currentData())

    def set_fps(
        self,
        source_fps: float | None,
        actual_fps: float,
        target_fps: float | None = None,
        target_is_max: bool = False,
        display_hz: float | None = None,
    ) -> None:
        source_text = "N/A" if source_fps is None else f"{source_fps:.1f}"
        target_text = (
            "Max"
            if target_is_max
            else "N/A"
            if target_fps is None
            else f"{target_fps:.1f}"
        )
        display_text = "N/A" if display_hz is None else f"{display_hz:.1f}"
        self.source_fps_label.setText(f"Source FPS: {source_text}")
        self.target_fps_label.setText(f"Target FPS: {target_text}")
        self.processing_fps_label.setText(f"Processing FPS: {actual_fps:.1f}")
        self.display_hz_label.setText(f"Display Hz: {display_text}")

    def set_loading(self, loading: bool) -> None:
        self.setEnabled(not loading)
