from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from .control_panel import ControlPanel


class InputSetupDialog(QDialog):
    applyRequested = Signal()
    forceReloadRequested = Signal()

    def __init__(self, controls: ControlPanel, parent=None):
        super().__init__(parent)
        self.controls = controls
        self._snapshot: dict | None = None
        self.setWindowTitle("Input Setup")
        self.setModal(True)
        self.resize(1120, 560)

        controls.load_topic_button.hide()
        controls.pcd_load_button.hide()

        layout = QVBoxLayout(self)
        layout.addWidget(controls)
        hint = QLabel("Scan Topics reads only bag metadata. Select a supported image topic before loading.")
        hint.setStyleSheet("color: #777;")
        layout.addWidget(hint)
        self.topic_preview = QTableWidget(0, 5)
        self.topic_preview.setHorizontalHeaderLabels(
            ["Topic", "ROS type", "Messages", "Format", "Status"]
        )
        self.topic_preview.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.topic_preview.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.topic_preview.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.topic_preview.horizontalHeader().setStretchLastSection(True)
        self.topic_preview.itemSelectionChanged.connect(self._preview_selection_changed)
        layout.addWidget(self.topic_preview, 1)
        self.topic_status = QLabel()
        self.topic_status.setStyleSheet("color: #a66a00;")
        layout.addWidget(self.topic_status)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.force_reload_button = QPushButton("Force Reload")
        self.force_reload_button.setToolTip(
            "Reload the selected Bag and PCD even when their paths are unchanged"
        )
        buttons.addButton(
            self.force_reload_button,
            QDialogButtonBox.ButtonRole.ResetRole,
        )
        self.apply_button = QPushButton("Apply and Load")
        self.apply_button.setDefault(True)
        buttons.addButton(
            self.apply_button,
            QDialogButtonBox.ButtonRole.AcceptRole,
        )
        buttons.rejected.connect(self.reject)
        self.apply_button.clicked.connect(self._apply)
        self.force_reload_button.clicked.connect(self._force_reload)
        layout.addWidget(buttons)
        self._preview_bag: str | None = None
        self._preview_custom_types: str | None = None
        self._preview_items = []
        controls.bag_path.textChanged.connect(self.invalidate_topic_preview)
        controls.custom_types_path.textChanged.connect(self.invalidate_topic_preview)

    def open_for_editing(self) -> None:
        if self.isVisible():
            self.raise_()
            self.activateWindow()
            return
        self._snapshot = self._capture()
        self.controls.set_changes_deferred(True)
        self.open()

    def set_topic_preview(self, bag_path: str, custom_types_path: str, previews) -> None:
        self._preview_bag = bag_path
        self._preview_custom_types = custom_types_path
        self._preview_items = list(previews)
        self.topic_preview.blockSignals(True)
        self.topic_preview.setRowCount(len(self._preview_items))
        selected_name = self.controls.topic.currentText()
        selected_row = -1
        for row, preview in enumerate(self._preview_items):
            values = (
                preview.name,
                preview.message_type,
                "" if preview.message_count is None else f"{preview.message_count:,}",
                preview.format_label,
                "Supported" if preview.supported else "Unsupported",
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if not preview.supported:
                    item.setForeground(self.palette().mid())
                self.topic_preview.setItem(row, column, item)
            if preview.supported and preview.name == selected_name:
                selected_row = row
        self.topic_preview.blockSignals(False)
        if selected_row >= 0:
            self.topic_preview.selectRow(selected_row)
        self._update_apply_enabled()

    def invalidate_topic_preview(self, *_args) -> None:
        self._preview_bag = None
        self._preview_custom_types = None
        self._preview_items = []
        self.topic_preview.blockSignals(True)
        self.topic_preview.setRowCount(0)
        self.topic_preview.blockSignals(False)
        self.controls.set_topics([])
        self._update_apply_enabled()

    def _preview_selection_changed(self) -> None:
        row = self.topic_preview.currentRow()
        if row < 0 or row >= len(self._preview_items):
            return
        preview = self._preview_items[row]
        if not preview.supported:
            self.topic_preview.clearSelection()
            self.controls.topic.setCurrentIndex(-1)
        else:
            index = self.controls.topic.findText(preview.name)
            self.controls.topic.setCurrentIndex(index)
        self._update_apply_enabled()

    def has_selected_supported_topic(self) -> bool:
        bag = self.controls.bag_path.text().strip()
        if not bag:
            return True
        if self._preview_bag != bag or self._preview_custom_types != self.controls.custom_types_path.text().strip():
            return False
        row = self.topic_preview.currentRow()
        return 0 <= row < len(self._preview_items) and self._preview_items[row].supported

    def _update_apply_enabled(self) -> None:
        ready = self.has_selected_supported_topic()
        self.apply_button.setEnabled(ready)
        self.force_reload_button.setEnabled(ready)
        if ready:
            self.topic_status.setText("")
        elif self.controls.bag_path.text().strip():
            self.topic_status.setText("Scan Topics and select one Supported image topic to load or reload this Bag.")
        else:
            self.topic_status.setText("")

    def _capture(self) -> dict:
        return {
            "dataset": self.controls.current_dataset_path(),
            "gt": self.controls.gt_path.text(),
            "estimation": self.controls.est_path.text(),
            "bag": self.controls.bag_path.text(),
            "topic": self.controls.topic.currentText(),
            "custom_types": self.controls.custom_types_path.text(),
            "pcd": self.controls.pcd_path.text(),
            "sync": self.controls.sync_mode.currentText(),
            "alignment": self.controls.alignment.currentText(),
            "max_dt": self.controls.max_time_diff.value(),
            "gt_offset": self.controls.gt_offset.value(),
            "estimation_offset": self.controls.estimation_offset.value(),
            "image_offset": self.controls.image_offset.value(),
            "pcd_offset": self.controls.pcd_offset.value(),
            "preload_limit": self.controls.preload_limit.value(),
            "decoded_cache_limit": self.controls.decoded_cache_limit.value(),
            "pcd_cache_limit": self.controls.pcd_cache_limit.value(),
        }

    def _restore(self, values: dict) -> None:
        self.controls.select_dataset_path(values["dataset"])
        self.controls.gt_path.setText(values["gt"])
        self.controls.est_path.setText(values["estimation"])
        self.controls.bag_path.setText(values["bag"])
        topic_index = self.controls.topic.findText(values["topic"])
        if topic_index >= 0:
            self.controls.topic.setCurrentIndex(topic_index)
        self.controls.custom_types_path.setText(values["custom_types"])
        self.controls.pcd_path.setText(values["pcd"])
        self.controls.sync_mode.setCurrentText(values["sync"])
        self.controls.alignment.setCurrentText(values["alignment"])
        self.controls.max_time_diff.setValue(values["max_dt"])
        self.controls.gt_offset.setValue(values["gt_offset"])
        self.controls.estimation_offset.setValue(values["estimation_offset"])
        self.controls.image_offset.setValue(values["image_offset"])
        self.controls.pcd_offset.setValue(values["pcd_offset"])
        self.controls.preload_limit.setValue(values["preload_limit"])
        self.controls.decoded_cache_limit.setValue(values["decoded_cache_limit"])
        self.controls.pcd_cache_limit.setValue(values["pcd_cache_limit"])

    def _apply(self) -> None:
        if not self.has_selected_supported_topic():
            return
        self.controls.set_changes_deferred(False)
        self._snapshot = None
        self.applyRequested.emit()
        self.accept()

    def _force_reload(self) -> None:
        if not self.has_selected_supported_topic():
            return
        self.controls.set_changes_deferred(False)
        self._snapshot = None
        self.forceReloadRequested.emit()
        self.accept()

    def reject(self) -> None:
        if self._snapshot is not None:
            self._restore(self._snapshot)
        # A scan belongs to this staged edit, so never retain it after Cancel.
        self.invalidate_topic_preview()
        self._snapshot = None
        self.controls.set_changes_deferred(False)
        super().reject()
