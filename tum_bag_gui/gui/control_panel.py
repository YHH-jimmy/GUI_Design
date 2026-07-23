from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QProgressBar,
    QSpinBox,
    QStyle,
    QToolButton,
    QWidget,
)


class ControlPanel(QWidget):
    datasetChanged = Signal(str)
    datasetAddRequested = Signal()
    datasetSetDefaultRequested = Signal()
    datasetManageRequested = Signal()
    gtBrowseRequested = Signal()
    estimationBrowseRequested = Signal()
    bagBrowseRequested = Signal()
    customTypesBrowseRequested = Signal()
    scanBagRequested = Signal()
    loadTopicRequested = Signal()
    cancelBagLoadRequested = Signal()
    settingsChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        root = QGridLayout(self)
        files = QGroupBox("Inputs")
        self.inputs_group = files
        file_layout = QGridLayout(files)
        self.dataset = QComboBox()
        self.dataset.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.dataset.setMinimumContentsLength(28)
        self.dataset.setPlaceholderText("No dataset selected")
        self.dataset.activated.connect(self._emit_dataset_changed)
        file_layout.addWidget(QLabel("Dataset"), 0, 0)
        file_layout.addWidget(self.dataset, 0, 1)

        dataset_actions = QHBoxLayout()
        dataset_actions.setContentsMargins(0, 0, 0, 0)
        self.dataset_add_button = self._tool_button(
            QStyle.StandardPixmap.SP_DirOpenIcon,
            "Add dataset root",
            self.datasetAddRequested,
        )
        self.dataset_default_button = self._tool_button(
            QStyle.StandardPixmap.SP_DialogApplyButton,
            "Set current dataset as default",
            self.datasetSetDefaultRequested,
        )
        self.dataset_manage_button = self._tool_button(
            QStyle.StandardPixmap.SP_FileDialogDetailedView,
            "Manage dataset roots",
            self.datasetManageRequested,
        )
        dataset_actions.addWidget(self.dataset_add_button)
        dataset_actions.addWidget(self.dataset_default_button)
        dataset_actions.addWidget(self.dataset_manage_button)
        file_layout.addLayout(dataset_actions, 0, 2, 1, 2)

        self.gt_path, self.gt_browse_button = self._file_row(
            file_layout, 1, "GT TUM", self.gtBrowseRequested
        )
        self.est_path, self.est_browse_button = self._file_row(
            file_layout, 2, "Estimation TUM", self.estimationBrowseRequested
        )
        self.bag_path = QLineEdit()
        file_layout.addWidget(QLabel("ROS2 bag"), 3, 0)
        file_layout.addWidget(self.bag_path, 3, 1)
        self.bag_browse_button = QPushButton("Browse")
        self.bag_browse_button.clicked.connect(self.bagBrowseRequested)
        file_layout.addWidget(self.bag_browse_button, 3, 2)
        self.scan_button = QPushButton("Scan")
        self.scan_button.clicked.connect(self.scanBagRequested)
        file_layout.addWidget(self.scan_button, 3, 3)
        self.topic = QComboBox()
        file_layout.addWidget(QLabel("Image topic"), 4, 0)
        file_layout.addWidget(self.topic, 4, 1, 1, 2)
        self.load_topic_button = QPushButton("Load")
        self.load_topic_button.clicked.connect(self.loadTopicRequested)
        file_layout.addWidget(self.load_topic_button, 4, 3)
        self.custom_types_path, self.custom_types_browse_button = self._file_row(
            file_layout,
            5,
            "Custom type TSV",
            self.customTypesBrowseRequested,
        )
        self.custom_types_path.setPlaceholderText("Optional; standard Image types work without TSV")
        self.bag_progress = QProgressBar()
        self.bag_progress.setTextVisible(True)
        self.bag_progress.setMinimumHeight(22)
        self.bag_progress.hide()
        self._progress_generation = 0
        file_layout.addWidget(self.bag_progress, 6, 0, 1, 3)
        self.cancel_bag_button = QPushButton("Cancel")
        self.cancel_bag_button.clicked.connect(self.cancelBagLoadRequested)
        self.cancel_bag_button.hide()
        file_layout.addWidget(self.cancel_bag_button, 6, 3)

        settings = QGroupBox("Synchronization")
        self.settings_group = settings
        settings_layout = QGridLayout(settings)
        self.sync_mode = QComboBox()
        self.sync_mode.addItems(["auto", "absolute", "relative"])
        self.alignment = QComboBox()
        self.alignment.addItems(["none", "origin", "se3"])
        self.alignment.setToolTip("se3 uses EVO-style Umeyama alignment with fixed scale")
        self.max_time_diff = self._double_spin(0.0, 10.0, 0.05, 0.001, 6)
        settings_layout.addWidget(QLabel("Sync"), 0, 0)
        settings_layout.addWidget(self.sync_mode, 0, 1)
        settings_layout.addWidget(QLabel("Alignment"), 0, 2)
        settings_layout.addWidget(self.alignment, 0, 3)
        settings_layout.addWidget(QLabel("Max dt (s)"), 0, 4)
        settings_layout.addWidget(self.max_time_diff, 0, 5)
        self.gt_offset = self._offset_row(settings_layout, 1, "GT offset")
        self.estimation_offset = self._offset_row(settings_layout, 2, "EST offset")
        self.image_offset = self._offset_row(settings_layout, 3, "Image offset", micro_steps=True)
        self.preload_limit = QSpinBox()
        self.preload_limit.setRange(1, 65536)
        self.preload_limit.setValue(512)
        self.preload_limit.setSuffix(" MB")
        settings_layout.addWidget(QLabel("Preload limit"), 4, 0)
        settings_layout.addWidget(self.preload_limit, 4, 1)
        self.decoded_cache_limit = QSpinBox()
        self.decoded_cache_limit.setRange(1, 65536)
        self.decoded_cache_limit.setValue(512)
        self.decoded_cache_limit.setSuffix(" MB")
        settings_layout.addWidget(QLabel("Decoded cache"), 4, 2)
        settings_layout.addWidget(self.decoded_cache_limit, 4, 3)

        root.addWidget(files, 0, 0)
        root.addWidget(settings, 0, 1)
        root.setColumnStretch(0, 3)
        root.setColumnStretch(1, 2)
        for widget in (
            self.sync_mode,
            self.alignment,
            self.max_time_diff,
            self.gt_offset,
            self.estimation_offset,
            self.image_offset,
            self.preload_limit,
            self.decoded_cache_limit,
        ):
            if isinstance(widget, QComboBox):
                widget.currentTextChanged.connect(self.settingsChanged)
            else:
                widget.valueChanged.connect(self.settingsChanged)

        self._bag_lock_widgets = (
            self.dataset,
            self.dataset_add_button,
            self.dataset_default_button,
            self.dataset_manage_button,
            self.gt_path,
            self.gt_browse_button,
            self.est_path,
            self.est_browse_button,
            self.bag_path,
            self.bag_browse_button,
            self.scan_button,
            self.topic,
            self.load_topic_button,
            self.custom_types_path,
            self.custom_types_browse_button,
            self.sync_mode,
            self.alignment,
            self.max_time_diff,
            self.gt_offset,
            self.estimation_offset,
            self.image_offset,
            self.preload_limit,
            self.decoded_cache_limit,
        )

    def _tool_button(
        self,
        icon: QStyle.StandardPixmap,
        tooltip: str,
        signal: Signal,
    ) -> QToolButton:
        button = QToolButton()
        button.setIcon(self.style().standardIcon(icon))
        button.setToolTip(tooltip)
        button.clicked.connect(signal)
        return button

    def _emit_dataset_changed(self, index: int) -> None:
        path = self.dataset.itemData(index)
        if path:
            self.datasetChanged.emit(str(path))

    def set_datasets(self, entries, selected_path: str | None = None) -> None:
        self.dataset.blockSignals(True)
        self.dataset.clear()
        selected_index = -1
        for entry in entries:
            suffix = "" if Path(entry.path).is_dir() else " [Missing]"
            default = " (default)" if entry.default else ""
            label = f"{entry.name}{default} - {entry.path}{suffix}"
            self.dataset.addItem(label, entry.path)
            index = self.dataset.count() - 1
            self.dataset.setItemData(
                index,
                entry.path,
                Qt.ItemDataRole.ToolTipRole,
            )
            if entry.path == selected_path:
                selected_index = index
        if selected_index >= 0:
            self.dataset.setCurrentIndex(selected_index)
        elif self.dataset.count():
            self.dataset.setCurrentIndex(0)
        else:
            self.dataset.setCurrentIndex(-1)
        self.dataset.blockSignals(False)
        enabled = self.dataset.currentIndex() >= 0
        self.dataset_default_button.setEnabled(enabled)

    def current_dataset_path(self) -> str | None:
        path = self.dataset.currentData()
        return str(path) if path else None

    def select_dataset_path(self, path: str | None) -> None:
        index = self.dataset.findData(path) if path else -1
        self.dataset.blockSignals(True)
        self.dataset.setCurrentIndex(index)
        self.dataset.blockSignals(False)
        self.dataset_default_button.setEnabled(index >= 0)

    @staticmethod
    def _file_row(
        layout: QGridLayout,
        row: int,
        label: str,
        signal: Signal,
    ) -> tuple[QLineEdit, QPushButton]:
        field = QLineEdit()
        button = QPushButton("Browse")
        button.clicked.connect(signal)
        layout.addWidget(QLabel(label), row, 0)
        layout.addWidget(field, row, 1, 1, 2)
        layout.addWidget(button, row, 3)
        return field, button

    @staticmethod
    def _double_spin(minimum: float, maximum: float, value: float, step: float, decimals: int) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setRange(minimum, maximum)
        spin.setValue(value)
        spin.setSingleStep(step)
        spin.setDecimals(decimals)
        return spin

    def _offset_row(self, layout: QGridLayout, row: int, label: str, micro_steps: bool = False) -> QDoubleSpinBox:
        spin = self._double_spin(-86400.0, 86400.0, 0.0, 0.01, 6)
        layout.addWidget(QLabel(label), row, 0)
        layout.addWidget(spin, row, 1)
        if micro_steps:
            buttons = QHBoxLayout()
            for delta in (-1.0, -0.1, -0.01, 0.01, 0.1, 1.0):
                button = QPushButton(f"{delta:+.3f}")
                button.setToolTip(f"Adjust image offset by {delta:+.3f} seconds")
                button.clicked.connect(lambda checked=False, d=delta: spin.setValue(spin.value() + d))
                buttons.addWidget(button)
            layout.addLayout(buttons, row, 2, 1, 4)
        return spin

    def set_topics(self, topics) -> None:
        selected = self.topic.currentText()
        self.topic.clear()
        for topic in topics:
            self.topic.addItem(topic.name, topic)
        index = self.topic.findText(selected)
        if index >= 0:
            self.topic.setCurrentIndex(index)

    def begin_bag_progress(self, scanning: bool = False) -> None:
        self._progress_generation += 1
        self.set_bag_loading(True)
        self.bag_progress.setRange(0, 0)
        self.bag_progress.setFormat(
            "Scanning image topics..." if scanning else "Preparing image frame index..."
        )
        self.bag_progress.show()
        self.cancel_bag_button.setEnabled(True)
        self.cancel_bag_button.setText("Cancel")
        self.cancel_bag_button.show()

    def update_bag_progress(self, current: int, total: int, payload_bytes: int) -> None:
        payload_mb = payload_bytes / (1024 * 1024)
        if total > 0:
            maximum = max(total, current, 1)
            self.bag_progress.setRange(0, maximum)
            self.bag_progress.setValue(min(current, maximum))
            percent = min(100.0, current * 100.0 / maximum)
            self.bag_progress.setFormat(
                f"Reading image frames: {current} / {total} ({percent:.1f}%) - {payload_mb:.1f} MB"
            )
        else:
            self.bag_progress.setRange(0, 0)
            self.bag_progress.setFormat(f"Reading image frames: {current} - {payload_mb:.1f} MB")

    def finish_bag_progress(self, frame_count: int, payload_bytes: int) -> None:
        self.set_bag_loading(False)
        self.cancel_bag_button.hide()
        self.bag_progress.setRange(0, max(frame_count, 1))
        self.bag_progress.setValue(frame_count)
        self.bag_progress.setFormat(
            f"Image index complete: {frame_count} frames - {payload_bytes / (1024 * 1024):.1f} MB"
        )
        generation = self._progress_generation
        QTimer.singleShot(1800, lambda: self._hide_bag_progress(generation))

    def finish_bag_scan(self, topic_count: int) -> None:
        self.set_bag_loading(False)
        self.cancel_bag_button.hide()
        self.bag_progress.setRange(0, 1)
        self.bag_progress.setValue(1)
        self.bag_progress.setFormat(
            f"Bag scan complete: {topic_count} supported image topic(s)"
        )
        generation = self._progress_generation
        QTimer.singleShot(1800, lambda: self._hide_bag_progress(generation))

    def fail_bag_progress(self) -> None:
        self.set_bag_loading(False)
        self.cancel_bag_button.hide()
        self.bag_progress.setRange(0, 1)
        self.bag_progress.setValue(0)
        self.bag_progress.setFormat("Unable to build image frame index")
        generation = self._progress_generation
        QTimer.singleShot(3000, lambda: self._hide_bag_progress(generation))

    def cancel_bag_progress(self) -> None:
        self.set_bag_loading(False)
        self.cancel_bag_button.hide()
        self.bag_progress.setRange(0, 1)
        self.bag_progress.setValue(0)
        self.bag_progress.setFormat("Bag loading cancelled")
        generation = self._progress_generation
        QTimer.singleShot(1800, lambda: self._hide_bag_progress(generation))

    def set_bag_loading(self, loading: bool) -> None:
        for widget in self._bag_lock_widgets:
            widget.setEnabled(not loading)
        if not loading and self.dataset.currentIndex() < 0:
            self.dataset_default_button.setEnabled(False)

    def show_cancelling(self) -> None:
        self.cancel_bag_button.setEnabled(False)
        self.cancel_bag_button.setText("Cancelling...")

    def _hide_bag_progress(self, generation: int) -> None:
        if generation == self._progress_generation:
            self.bag_progress.hide()
