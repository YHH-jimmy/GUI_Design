from PySide6.QtWidgets import QFormLayout, QGroupBox, QLabel, QHBoxLayout, QWidget


class MetricsPanel(QGroupBox):
    def __init__(self, parent=None):
        super().__init__("Synchronization and error", parent)
        self.labels: dict[str, QLabel] = {}
        row = QHBoxLayout(self)
        left = QFormLayout()
        right = QFormLayout()
        for key, label in (
            ("gt_status", "GT"),
            ("est_status", "EST"),
            ("gt_position", "GT position"),
            ("est_position", "EST position"),
            ("translation", "Translation error"),
            ("vector", "Error XYZ"),
        ):
            self.labels[key] = QLabel("N/A")
            left.addRow(label, self.labels[key])
        for key, label in (
            ("matched", "Matched poses"),
            ("mean", "Mean error"),
            ("rmse", "RMSE"),
            ("maximum", "Maximum error"),
            ("orientation", "GT orientation"),
            ("sync_mode", "Resolved sync"),
        ):
            self.labels[key] = QLabel("N/A")
            right.addRow(label, self.labels[key])
        row.addLayout(left, 1)
        row.addLayout(right, 1)

    def clear(self) -> None:
        for label in self.labels.values():
            label.setText("N/A")

    @staticmethod
    def _position(value) -> str:
        return "N/A" if value is None else f"[{value[0]:.3f}, {value[1]:.3f}, {value[2]:.3f}] m"

    @staticmethod
    def _metric(value) -> str:
        return "N/A" if value is None else f"{value:.4f} m"

    def update_metrics(self, result, statistics, position_only: bool, resolved_mode: str) -> None:
        self.labels["gt_status"].setText(
            f"MATCH  dt={result.gt.time_difference:+.6f} s" if result.gt.matched else "NO MATCH"
        )
        self.labels["est_status"].setText(
            f"MATCH  dt={result.estimation.time_difference:+.6f} s"
            if result.estimation.matched
            else "NO MATCH"
        )
        self.labels["gt_position"].setText(self._position(result.gt.position))
        self.labels["est_position"].setText(self._position(result.estimation.position))
        self.labels["translation"].setText(self._metric(result.translation_error))
        self.labels["vector"].setText(self._position(result.error_vector))
        self.labels["matched"].setText(str(statistics.matched_poses))
        self.labels["mean"].setText(self._metric(statistics.mean))
        self.labels["rmse"].setText(self._metric(statistics.rmse))
        self.labels["maximum"].setText(self._metric(statistics.maximum))
        self.labels["orientation"].setText("N/A (position-only GT)" if position_only else "Available")
        self.labels["sync_mode"].setText(resolved_mode)
