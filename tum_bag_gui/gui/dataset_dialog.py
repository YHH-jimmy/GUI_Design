from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from tum_bag_gui.core.dataset_registry import DatasetRegistry


class DatasetManagerDialog(QDialog):
    def __init__(self, registry: DatasetRegistry, parent=None):
        super().__init__(parent)
        self.registry = registry
        self.setWindowTitle("Manage dataset roots")
        self.resize(820, 360)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Name", "Path", "Default"])
        self.table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.table.horizontalHeader().setStretchLastSection(False)
        self.table.horizontalHeader().setSectionResizeMode(
            0, self.table.horizontalHeader().ResizeMode.ResizeToContents
        )
        self.table.horizontalHeader().setSectionResizeMode(
            1, self.table.horizontalHeader().ResizeMode.Stretch
        )
        self.table.horizontalHeader().setSectionResizeMode(
            2, self.table.horizontalHeader().ResizeMode.ResizeToContents
        )

        actions = QHBoxLayout()
        self.add_button = QPushButton("Add")
        self.rename_button = QPushButton("Rename")
        self.relocate_button = QPushButton("Change path")
        self.default_button = QPushButton("Set default")
        self.open_button = QPushButton("Open")
        self.remove_button = QPushButton("Remove")
        for button in (
            self.add_button,
            self.rename_button,
            self.relocate_button,
            self.default_button,
            self.open_button,
            self.remove_button,
        ):
            actions.addWidget(button)
        actions.addStretch(1)

        close_buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Close
        )
        close_buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(self.table)
        layout.addLayout(actions)
        layout.addWidget(close_buttons)

        self.add_button.clicked.connect(self._add)
        self.rename_button.clicked.connect(self._rename)
        self.relocate_button.clicked.connect(self._relocate)
        self.default_button.clicked.connect(self._set_default)
        self.open_button.clicked.connect(self._open)
        self.remove_button.clicked.connect(self._remove)
        self.table.itemSelectionChanged.connect(self._update_actions)
        self._refresh()

    def _selected_path(self) -> str | None:
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        return None if item is None else item.data(Qt.ItemDataRole.UserRole)

    def _refresh(self, selected_path: str | None = None) -> None:
        self.table.setRowCount(0)
        selected_row = -1
        for entry in self.registry.ordered_entries():
            row = self.table.rowCount()
            self.table.insertRow(row)
            name_item = QTableWidgetItem(entry.name)
            name_item.setData(Qt.ItemDataRole.UserRole, entry.path)
            path_item = QTableWidgetItem(entry.path)
            default_item = QTableWidgetItem("Yes" if entry.default else "")
            if not Path(entry.path).is_dir():
                missing_color = QColor("#b42318")
                name_item.setForeground(missing_color)
                path_item.setForeground(missing_color)
                path_item.setText(f"{entry.path} [Missing]")
            self.table.setItem(row, 0, name_item)
            self.table.setItem(row, 1, path_item)
            self.table.setItem(row, 2, default_item)
            if entry.path == selected_path:
                selected_row = row
        if selected_row >= 0:
            self.table.selectRow(selected_row)
        elif self.table.rowCount():
            self.table.selectRow(0)
        self._update_actions()

    def _save_and_refresh(self, selected_path: str | None = None) -> None:
        try:
            self.registry.save()
        except Exception as exc:
            QMessageBox.critical(self, "Unable to save datasets", str(exc))
            return
        self._refresh(selected_path)

    def _add(self) -> None:
        path = QFileDialog.getExistingDirectory(
            self,
            "Add dataset root",
            str(Path.home()),
        )
        if not path:
            return
        try:
            entry = self.registry.add(path)
        except Exception as exc:
            QMessageBox.critical(self, "Unable to add dataset", str(exc))
            return
        self._save_and_refresh(entry.path)

    def _rename(self) -> None:
        path = self._selected_path()
        if path is None:
            return
        entry = self.registry.get(path)
        if entry is None:
            return
        name, accepted = QInputDialog.getText(
            self,
            "Rename dataset",
            "Display name",
            text=entry.name,
        )
        if not accepted:
            return
        try:
            self.registry.rename(path, name)
        except Exception as exc:
            QMessageBox.critical(self, "Unable to rename dataset", str(exc))
            return
        self._save_and_refresh(path)

    def _relocate(self) -> None:
        path = self._selected_path()
        if path is None:
            return
        new_path = QFileDialog.getExistingDirectory(
            self,
            "Change dataset root",
            path if Path(path).is_dir() else str(Path.home()),
        )
        if not new_path:
            return
        try:
            entry = self.registry.relocate(path, new_path)
        except Exception as exc:
            QMessageBox.critical(self, "Unable to change dataset path", str(exc))
            return
        self._save_and_refresh(entry.path)

    def _set_default(self) -> None:
        path = self._selected_path()
        if path is None:
            return
        self.registry.set_default(path)
        self._save_and_refresh(path)

    def _open(self) -> None:
        path = self._selected_path()
        if path is None:
            return
        if not Path(path).is_dir():
            QMessageBox.warning(
                self,
                "Dataset path missing",
                f"Dataset directory does not exist:\n{path}",
            )
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def _remove(self) -> None:
        path = self._selected_path()
        if path is None:
            return
        entry = self.registry.get(path)
        if entry is None:
            return
        answer = QMessageBox.question(
            self,
            "Remove dataset record",
            f"Remove '{entry.name}' from the list?\n\nNo files will be deleted.",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.registry.remove(path)
        self._save_and_refresh()

    def _update_actions(self) -> None:
        enabled = self._selected_path() is not None
        for button in (
            self.rename_button,
            self.relocate_button,
            self.default_button,
            self.open_button,
            self.remove_button,
        ):
            button.setEnabled(enabled)
