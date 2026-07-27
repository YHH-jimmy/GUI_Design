import logging
from dataclasses import dataclass
import time
import traceback
from pathlib import Path
from threading import Event
from typing import TYPE_CHECKING, Callable

import numpy as np
from PySide6.QtCore import (
    QObject,
    QRect,
    QRunnable,
    QSettings,
    Qt,
    QThreadPool,
    QTimer,
    Signal,
    Slot,
)
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QFileDialog,
    QMainWindow,
    QMessageBox,
    QProgressDialog,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from tum_bag_gui.bag.bag_reader import (
    BagFrameSource,
    BagLoadCancelled,
    build_frame_source,
    build_frame_source_profiled,
)
from tum_bag_gui.bag.custom_types import (
    ImageTypeRegistry,
    default_custom_types_path,
)
from tum_bag_gui.bag.frame_index import DecodedFrameCache, ImageTopic
from tum_bag_gui.bag.image_decoder import decode_image
from tum_bag_gui.bag.topic_scanner import scan_bag_topics
from tum_bag_gui.core.dataset_registry import DatasetRegistry
from tum_bag_gui.core.fps_tracker import PlaybackFpsTracker, estimate_source_fps
from tum_bag_gui.core.playback_controller import (
    monotonic_playback_times,
    playback_interval_ms,
    realtime_target_index,
    target_playback_fps,
)
from tum_bag_gui.core.recording import (
    FfmpegVideoWriter,
    RecordingSettings,
    ffmpeg_path,
    recording_frame_count,
    recording_source_index,
    settings_to_dict,
    write_recording_metadata,
)
from tum_bag_gui.core.session import SessionConfig, load_session, save_session
from tum_bag_gui.core.synchronizer import Synchronizer
from tum_bag_gui.pcd import (
    MapAccumulator,
    MapSnapshot,
    PcdCloudCache,
    PcdPlaybackSource,
    load_playback_source,
    read_pcd,
)
from tum_bag_gui.tum.trajectory import TumTrajectory
from tum_bag_gui.tum.tum_parser import parse_tum_file

from .control_panel import ControlPanel
from .dataset_dialog import DatasetManagerDialog
from .image_panel import ImagePanel
from .input_setup_dialog import InputSetupDialog
from .input_summary_bar import InputSummaryBar
from .metrics_panel import MetricsPanel
from .recording_dialog import RecordingDialog
from .timeline_panel import TimelinePanel
from .trajectory_panel import TrajectoryPanel
from .scene_settings_dialog import SceneSettings
from .workspace import (
    DockedViewContainer,
    ViewDescriptor,
    ViewManager,
)

if TYPE_CHECKING:
    from tum_bag_gui.profiling import PerformanceProfiler

LOGGER = logging.getLogger(__name__)


@dataclass
class RecordingRun:
    settings: RecordingSettings
    writer: FfmpegVideoWriter
    start_index: int
    end_index: int
    total_frames: int
    original_index: int
    camera: dict
    appearance: dict
    lock_state: dict
    progress: QProgressDialog
    next_frame: int = 0
    prepared_frame: int = -1
    prepared_source_index: int = -1
    finishing: bool = False
    cancelled: bool = False
    failure: str | None = None


class WorkerSignals(QObject):
    completed = Signal(object)
    failed = Signal(str, str)
    progress = Signal(object, object, object)


class FunctionWorker(QRunnable):
    def __init__(self, function: Callable, progress_aware: bool = False):
        super().__init__()
        self.function = function
        self.progress_aware = progress_aware
        self.signals = WorkerSignals()

    @Slot()
    def run(self) -> None:
        try:
            result = self.function(self.signals.progress.emit) if self.progress_aware else self.function()
        except Exception as exc:
            try:
                self.signals.failed.emit(str(exc), traceback.format_exc())
            except RuntimeError:
                pass
        else:
            try:
                self.signals.completed.emit(result)
            except RuntimeError:
                pass


class MainWindow(QMainWindow):
    def __init__(
        self,
        args,
        parent=None,
        profiler: "PerformanceProfiler | None" = None,
        dataset_registry: DatasetRegistry | None = None,
        window_settings: QSettings | None = None,
    ):
        super().__init__(parent)
        self.args = args
        self.profiler = profiler
        self.window_settings = window_settings or QSettings(
            "YHH-jimmy",
            "TUM Bag GUI",
        )
        self.setWindowTitle("TUM + ROS2 Bag Comparison")
        self.gt: TumTrajectory | None = None
        self.estimation: TumTrajectory | None = None
        self.image_topics = []
        self.frame_source: BagFrameSource | None = None
        self.image_type_registry = ImageTypeRegistry()
        self.decoded_cache: DecodedFrameCache | None = None
        self.pcd_source: PcdPlaybackSource | None = None
        self.pcd_cache: PcdCloudCache | None = None
        self.map_accumulator: MapAccumulator | None = None
        self.synchronizer: Synchronizer | None = None
        self.current_index = 0
        self._frame_request_token = 0
        self._playing = False
        self._source_fps: float | None = None
        self._fps_tracker = PlaybackFpsTracker()
        self._session_path: Path | None = None
        self.dataset_registry = dataset_registry or DatasetRegistry()
        self._dataset_registry_error: str | None = None
        try:
            self.dataset_registry.load()
        except Exception as exc:
            self.dataset_registry.entries = []
            self._dataset_registry_error = str(exc)
            LOGGER.error("Unable to load dataset registry: %s", exc)
        default_dataset = self.dataset_registry.default_entry()
        self._selected_dataset_path = (
            None if default_dataset is None else default_dataset.path
        )
        self._pending_topic: str | None = None
        self._pending_pcd_path: str | None = None
        self._workers: set[FunctionWorker] = set()
        self._bag_busy = False
        self._closing = False
        self._bag_generation = 0
        self._bag_cancel_event: Event | None = None
        self._active_load_kind = "bag"
        self._tum_generation = 0
        self._decode_generation = 0
        self._decode_queue: list[tuple[int, int]] = []
        self._decode_pending: set[int] = set()
        self._decode_active: dict[int, int] = {}
        self._decode_failures: dict[int, tuple[str, str]] = {}
        self._desired_image_index: int | None = None
        self._awaiting_display_index: int | None = None
        self._map_generation = 0
        self._map_active_generation: int | None = None
        self._map_desired_keyframe = -1
        self._map_displayed_keyframe = -2
        self._awaiting_map_keyframe: int | None = None
        self._pcd_prefetch_generation = 0
        self._pcd_as_est = False
        self._pending_pcd_as_est = False
        self._map_max_points = int(getattr(args, "map_max_points", 2_000_000))
        self._playback_times = np.empty(0, dtype=np.float64)
        self._playback_anchor_index = 0
        self._playback_anchor_ns = 0
        self._recording_run: RecordingRun | None = None
        self.thread_pool = QThreadPool.globalInstance()
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._advance_playback)
        self.recording_timer = QTimer(self)
        self.recording_timer.setSingleShot(True)
        self.recording_timer.timeout.connect(self._recording_tick)
        self.controls = ControlPanel()
        self.input_setup_dialog = InputSetupDialog(self.controls, self)
        self.input_summary = InputSummaryBar()
        self._refresh_dataset_controls()
        default_types = default_custom_types_path()
        if default_types is not None:
            self.controls.custom_types_path.setText(str(default_types))
        self.image_panel = ImagePanel()
        self.trajectory_panel = TrajectoryPanel()
        self.metrics_panel = MetricsPanel()
        self.timeline = TimelinePanel()
        self.workspace = QSplitter(Qt.Orientation.Horizontal)
        self.trajectory_host = DockedViewContainer()
        self.workspace.addWidget(self.image_panel)
        self.workspace.addWidget(self.trajectory_host)
        self.workspace.setStretchFactor(0, 1)
        self.workspace.setStretchFactor(1, 1)
        central = QWidget()
        layout = QVBoxLayout(central)
        layout.addWidget(self.input_summary)
        layout.addWidget(self.workspace, 1)
        layout.addWidget(self.metrics_panel)
        layout.addWidget(self.timeline)
        self.setCentralWidget(central)
        self._create_menus()
        self.view_manager = ViewManager(
            self.window_settings,
            self.view_menu,
            self,
        )
        self.detach_trajectory_action = self.view_manager.register(
            ViewDescriptor(
                view_id="trajectory",
                title="Trajectory / 3D View",
                widget=self.trajectory_panel,
                default_size=(1000, 700),
                size_provider=self.trajectory_panel.recording_frame_size,
                refresh=self._refresh_trajectory_opengl,
            ),
            self.trajectory_host,
        )
        self._migrate_legacy_trajectory_view_state()
        self._connect_signals()
        self.statusBar().showMessage("Ready")
        if self._dataset_registry_error:
            QTimer.singleShot(0, self._show_dataset_registry_error)
        QTimer.singleShot(0, self.view_manager.restore_all)
        QTimer.singleShot(
            0,
            lambda: self.workspace.setSizes([700, 700]),
        )
        QTimer.singleShot(0, self._load_initial_inputs)

    def _create_menus(self) -> None:
        file_menu = self.menuBar().addMenu("File")
        self.open_session_action = file_menu.addAction(
            "Open session", self._open_session_dialog
        )
        self.save_session_action = file_menu.addAction(
            "Save session", self._save_session
        )
        self.save_session_as_action = file_menu.addAction(
            "Save session as", self._save_session_as
        )
        file_menu.addSeparator()
        self.exit_action = file_menu.addAction("Exit", self.close)
        self.view_menu = self.menuBar().addMenu("View")
        recording_menu = self.menuBar().addMenu("Recording")
        self.record_3d_action = recording_menu.addAction(
            "Record 3D playback...", self._open_recording_dialog
        )
        self.cancel_recording_action = recording_menu.addAction(
            "Cancel recording", self._cancel_recording
        )
        self.cancel_recording_action.setEnabled(False)
        help_menu = self.menuBar().addMenu("Help")
        self.about_action = help_menu.addAction("About", self._show_about)

    def _connect_signals(self) -> None:
        self.controls.datasetChanged.connect(self._dataset_changed)
        self.controls.datasetAddRequested.connect(self._add_dataset)
        self.controls.datasetSetDefaultRequested.connect(
            self._set_default_dataset
        )
        self.controls.datasetManageRequested.connect(self._manage_datasets)
        self.controls.gtBrowseRequested.connect(lambda: self._browse_tum("gt"))
        self.controls.estimationBrowseRequested.connect(lambda: self._browse_tum("estimation"))
        self.controls.bagBrowseRequested.connect(self._browse_bag)
        self.controls.pcdBrowseRequested.connect(self._browse_pcd)
        self.controls.pcdLoadRequested.connect(self._load_pcd_playback)
        self.controls.customTypesBrowseRequested.connect(self._browse_custom_types)
        self.controls.scanBagRequested.connect(self._scan_bag)
        self.controls.loadTopicRequested.connect(self._load_selected_topic)
        self.controls.cancelBagLoadRequested.connect(self._cancel_bag_load)
        self.controls.settingsChanged.connect(self._settings_changed)
        self.controls.progressChanged.connect(self.input_summary.set_progress)
        self.input_summary.setupRequested.connect(self._open_input_setup)
        self.input_summary.cancelRequested.connect(self._cancel_bag_load)
        self.input_setup_dialog.applyRequested.connect(self._apply_input_setup)
        self.input_setup_dialog.forceReloadRequested.connect(self._force_reload_inputs)
        self.timeline.firstRequested.connect(lambda: self._set_frame(0))
        self.timeline.previousRequested.connect(lambda: self._set_frame(self.current_index - 1))
        self.timeline.nextRequested.connect(lambda: self._set_frame(self.current_index + 1))
        self.timeline.lastRequested.connect(self._last_frame)
        self.timeline.seekRequested.connect(self._set_frame)
        self.timeline.playPauseRequested.connect(self._toggle_playback)
        self.timeline.playbackSettingsChanged.connect(
            self._playback_settings_changed
        )
        self.timeline.previewScaleChanged.connect(self._preview_scale_changed)
        self.trajectory_panel.mapSettingsChanged.connect(self._map_settings_changed)
        self.trajectory_panel.appearanceChanged.connect(self._appearance_changed)
        self.trajectory_panel.screenshotSaved.connect(
            lambda path: self.statusBar().showMessage(
                f"Screenshot saved: {path}",
                5000,
            )
        )
        self.trajectory_panel.usePcdAsEstRequested.connect(self._use_pcd_as_est)
        self._update_input_summary()

    def _open_input_setup(self) -> None:
        if not self._bag_busy:
            self.input_setup_dialog.open_for_editing()

    def _refresh_trajectory_opengl(self) -> None:
        if self._closing:
            return
        self.trajectory_panel.refresh_opengl_context()

    def _migrate_legacy_trajectory_view_state(self) -> None:
        new_prefix = "workspace/views/trajectory"
        if not self.window_settings.contains(f"{new_prefix}/detached"):
            if self.window_settings.contains("trajectory_dock/floating"):
                self.window_settings.setValue(
                    f"{new_prefix}/detached",
                    self.window_settings.value(
                        "trajectory_dock/floating",
                        False,
                        type=bool,
                    ),
                )
        if (
            not self.window_settings.contains(f"{new_prefix}/geometry")
            and self.window_settings.contains("trajectory_dock/geometry")
        ):
            self.window_settings.setValue(
                f"{new_prefix}/geometry",
                self.window_settings.value("trajectory_dock/geometry"),
            )

    @staticmethod
    def _same_path(first: str | Path, second: str | Path) -> bool:
        return Path(first).expanduser().resolve() == Path(second).expanduser().resolve()

    def _pcd_input_is_loaded(self, selected: str) -> bool:
        if self.pcd_source is None:
            return False
        path = Path(selected).expanduser().resolve()
        root = self.pcd_source.metadata.root.resolve()
        return path == root or (path / "playback").resolve() == root

    def _force_reload_inputs(self) -> None:
        self._release_loaded_sources_for_reload()
        self._apply_input_setup(force_reload=True)

    def _release_loaded_sources_for_reload(self) -> None:
        """Release old payloads before a force reload so RAM cannot double up."""
        self._pause()
        self._invalidate_decode_pipeline(clear_cache=True)
        if self.frame_source is not None:
            self.frame_source.serialized_cache.clear()
        self.frame_source = None
        self.decoded_cache = None
        self.image_panel.clear()
        self.timeline.set_frame_count(0, True)
        self._source_fps = None
        self._playback_times = np.empty(0, dtype=np.float64)

        was_pcd_estimation = self._pcd_as_est
        self._map_generation += 1
        self._pcd_prefetch_generation += 1
        if self.pcd_cache is not None:
            self.pcd_cache.clear()
        self.pcd_source = None
        self.pcd_cache = None
        self.map_accumulator = None
        self.trajectory_panel.clear_map()
        if was_pcd_estimation:
            self.estimation = None
            self._pcd_as_est = False
            self._pending_pcd_as_est = True
        self.synchronizer = None
        self.current_index = 0

    def _apply_input_setup(self, force_reload: bool = False) -> None:
        draft = {
            "dataset": self.controls.current_dataset_path(),
            "gt": self.controls.gt_path.text().strip(),
            "estimation": self.controls.est_path.text().strip(),
            "bag": self.controls.bag_path.text().strip(),
            "topic": self.controls.topic.currentText(),
            "pcd": self.controls.pcd_path.text().strip(),
        }
        if draft["dataset"] and draft["dataset"] != self._selected_dataset_path:
            self._dataset_changed(draft["dataset"])
            self.controls.gt_path.setText(draft["gt"])
            self.controls.est_path.setText(draft["estimation"])
            self.controls.bag_path.setText(draft["bag"])
            self.controls.pcd_path.setText(draft["pcd"])

        for kind, value in (
            ("gt", draft["gt"]),
            ("estimation", draft["estimation"]),
        ):
            trajectory = self.gt if kind == "gt" else self.estimation
            if not value:
                if trajectory is not None:
                    if kind == "gt":
                        self.gt = None
                    else:
                        self.estimation = None
                        self._pcd_as_est = False
                continue
            if trajectory is None or not self._same_path(
                trajectory.source_path, value
            ):
                self._load_tum(value, kind)

        pcd_needs_load = bool(
            draft["pcd"]
            and (force_reload or not self._pcd_input_is_loaded(draft["pcd"]))
        )
        if not draft["pcd"] and self.pcd_source is not None:
            if self._pcd_as_est:
                self.estimation = None
                self._pcd_as_est = False
            self.pcd_source = None
            self.pcd_cache = None
            self.map_accumulator = None
            self.trajectory_panel.clear_map()

        bag_is_loaded = bool(
            draft["bag"]
            and self.frame_source is not None
            and self._same_path(self.frame_source.bag_path, draft["bag"])
            and (
                not draft["topic"]
                or self.frame_source.topic.name == draft["topic"]
            )
        )
        if not draft["bag"] and self.frame_source is not None:
            self._invalidate_decode_pipeline(clear_cache=True)
            self.frame_source = None
            self.decoded_cache = None
            self.image_topics = []
            self.controls.set_topics([])
            self.image_panel.clear()

        self._settings_changed()

        if draft["bag"] and (force_reload or not bag_is_loaded):
            self._pending_topic = draft["topic"] or None
            self._pending_pcd_path = draft["pcd"] if pcd_needs_load else None
            self._load_selected_topic()
        elif pcd_needs_load:
            self.controls.pcd_path.setText(draft["pcd"])
            self._load_pcd_playback()
        else:
            self._update_input_summary()

    def _update_input_summary(self) -> None:
        dataset_path = self._selected_dataset_path
        dataset = Path(dataset_path).name if dataset_path else "None"
        image = (
            f"{self.frame_source.topic.name} ({len(self.frame_source):,})"
            if self.frame_source is not None
            else "None"
        )
        pcd = (
            f"{len(self.pcd_source.records):,} keyframes"
            if self.pcd_source is not None
            else "None"
        )
        sync = self.controls.sync_mode.currentText()
        self.input_summary.set_summary(
            f"Dataset: {dataset} | Image: {image} | PCD: {pcd} | Sync: {sync}"
        )

    def _run_worker(
        self,
        function: Callable,
        completed: Callable[[object], None],
        failed: Callable[[str, str], None] | None = None,
        progress: Callable[[int, int, int], None] | None = None,
        progress_aware: bool = False,
    ) -> None:
        worker = FunctionWorker(function, progress_aware=progress_aware)
        self._workers.add(worker)

        def handle_completed(result: object) -> None:
            try:
                completed(result)
            finally:
                self._workers.discard(worker)

        def handle_failed(message: str, details: str) -> None:
            try:
                (failed or self._worker_failed)(message, details)
            finally:
                self._workers.discard(worker)

        worker.signals.completed.connect(handle_completed)
        worker.signals.failed.connect(handle_failed)
        if progress is not None:
            worker.signals.progress.connect(progress)
        self.thread_pool.start(worker)

    def _worker_failed(self, message: str, details: str) -> None:
        LOGGER.error("Background operation failed:\n%s", details)
        self.statusBar().showMessage("Operation failed")
        QMessageBox.critical(self, "Operation failed", message)

    def _set_bag_busy(self, busy: bool) -> None:
        self._bag_busy = busy
        self.controls.set_bag_loading(busy)
        self.input_summary.set_loading(busy)
        self.timeline.set_loading(busy)
        self.image_panel.setEnabled(not busy)
        self.trajectory_panel.setEnabled(not busy)
        self.metrics_panel.setEnabled(not busy)
        for action in (
            self.open_session_action,
            self.save_session_action,
            self.save_session_as_action,
            self.record_3d_action,
            self.about_action,
        ):
            action.setEnabled(not busy)
        self.view_manager.set_available("trajectory", not busy)

    def _begin_bag_operation(self, scanning: bool) -> tuple[int, Event]:
        self._pause()
        self._active_load_kind = "bag"
        self._bag_generation += 1
        generation = self._bag_generation
        cancel_event = Event()
        self._bag_cancel_event = cancel_event
        self._set_bag_busy(True)
        self.controls.begin_bag_progress(scanning=scanning)
        return generation, cancel_event

    def _begin_pcd_operation(self) -> tuple[int, Event]:
        self._pause()
        self._active_load_kind = "pcd"
        self._bag_generation += 1
        generation = self._bag_generation
        cancel_event = Event()
        self._bag_cancel_event = cancel_event
        self._set_bag_busy(True)
        self.controls.begin_pcd_progress()
        return generation, cancel_event

    def _bag_operation_is_current(self, generation: int) -> bool:
        return generation == self._bag_generation

    def _finish_bag_lock(self, generation: int) -> bool:
        if not self._bag_operation_is_current(generation):
            return False
        self._bag_cancel_event = None
        self._set_bag_busy(False)
        return True

    def _cancel_bag_load(self) -> None:
        if not self._bag_busy or self._bag_cancel_event is None:
            return
        self._bag_cancel_event.set()
        self.controls.show_cancelling()
        label = "PCD playback" if self._active_load_kind == "pcd" else "bag"
        self.statusBar().showMessage(f"Cancelling {label} loading...")

    def _bag_worker_failed(
        self,
        generation: int,
        message: str,
        details: str,
    ) -> None:
        if not self._bag_operation_is_current(generation):
            return
        cancelled = (
            self._bag_cancel_event is not None and self._bag_cancel_event.is_set()
        ) or "loading was cancelled" in message.lower()
        if not self._finish_bag_lock(generation):
            return
        if cancelled:
            self.controls.cancel_bag_progress()
            label = "PCD playback" if self._active_load_kind == "pcd" else "Bag"
            self.statusBar().showMessage(f"{label} loading cancelled")
            return
        if self._active_load_kind == "pcd":
            self.controls.fail_pcd_progress()
        else:
            self.controls.fail_bag_progress()
        self._worker_failed(message, details)

    def _invalidate_decode_pipeline(self, clear_cache: bool = True) -> None:
        self._decode_generation += 1
        self._decode_queue.clear()
        self._decode_pending.clear()
        self._decode_failures.clear()
        self._desired_image_index = None
        self._awaiting_display_index = None
        if clear_cache and self.decoded_cache is not None:
            self.decoded_cache.clear()

    def _show_dataset_registry_error(self) -> None:
        QMessageBox.warning(
            self,
            "Unable to load dataset roots",
            f"{self._dataset_registry_error}\n\n"
            f"Config: {self.dataset_registry.config_path}",
        )

    def _save_dataset_registry(self) -> bool:
        try:
            self.dataset_registry.save()
        except Exception as exc:
            QMessageBox.critical(self, "Unable to save dataset roots", str(exc))
            return False
        return True

    def _refresh_dataset_controls(
        self,
        selected_path: str | None = None,
    ) -> None:
        selected = (
            selected_path
            if selected_path is not None
            else self._selected_dataset_path
        )
        if selected is None:
            default_entry = self.dataset_registry.default_entry()
            selected = None if default_entry is None else default_entry.path
        self.controls.set_datasets(
            self.dataset_registry.ordered_entries(),
            selected,
        )
        self._selected_dataset_path = self.controls.current_dataset_path()
        self._update_input_summary()

    def _dataset_browse_root(self) -> str:
        path = self.controls.current_dataset_path()
        if path and Path(path).is_dir():
            return path
        if path:
            self.statusBar().showMessage(
                f"Dataset directory is missing: {path}"
            )
        return str(Path.home())

    @staticmethod
    def _existing_file_parent(value: str) -> str:
        if value:
            path = Path(value).expanduser()
            if path.is_file():
                return str(path.parent)
            if path.parent.is_dir():
                return str(path.parent)
        return str(Path.home())

    def _add_dataset(self) -> None:
        path = QFileDialog.getExistingDirectory(
            self,
            "Add dataset root",
            self._dataset_browse_root(),
        )
        if not path:
            return
        try:
            entry = self.dataset_registry.add(path)
        except Exception as exc:
            QMessageBox.critical(self, "Unable to add dataset", str(exc))
            return
        if not self._save_dataset_registry():
            return
        previous = self._selected_dataset_path
        self.controls.set_datasets(
            self.dataset_registry.ordered_entries(),
            previous,
        )
        self.controls.select_dataset_path(previous)
        self._selected_dataset_path = previous
        if self.controls.changes_deferred:
            self.controls.select_dataset_path(entry.path)
        else:
            self._dataset_changed(entry.path)

    def _set_default_dataset(self) -> None:
        path = self.controls.current_dataset_path()
        if path is None:
            return
        try:
            self.dataset_registry.set_default(path)
        except Exception as exc:
            QMessageBox.critical(self, "Unable to set default dataset", str(exc))
            return
        if self._save_dataset_registry():
            self._refresh_dataset_controls(path)
            self.statusBar().showMessage(f"Default dataset: {path}")

    def _manage_datasets(self) -> None:
        previous = self._selected_dataset_path
        dialog = DatasetManagerDialog(self.dataset_registry, self)
        dialog.exec()
        selected = (
            previous
            if previous and self.dataset_registry.get(previous) is not None
            else None
        )
        if selected is None:
            default_entry = self.dataset_registry.default_entry()
            selected = None if default_entry is None else default_entry.path
        self._refresh_dataset_controls(selected)
        if selected != previous:
            self._selected_dataset_path = selected
            self._clear_dataset_sources()

    def _dataset_changed(self, path: str) -> None:
        if path == self._selected_dataset_path:
            try:
                self.dataset_registry.touch(path)
                self._save_dataset_registry()
            except Exception:
                pass
            return
        if self._bag_busy:
            self.controls.select_dataset_path(self._selected_dataset_path)
            return
        if (
            self.gt is not None
            or self.frame_source is not None
            or self.pcd_source is not None
            or self._playing
        ):
            answer = QMessageBox.question(
                self,
                "Change dataset",
                "Changing the dataset clears the loaded GT, ROS2 Bag, and PCD playback.\n"
                "The Estimation trajectory will be kept.\n\nContinue?",
            )
            if answer != QMessageBox.StandardButton.Yes:
                self.controls.select_dataset_path(
                    self._selected_dataset_path
                )
                return
        previous = self._selected_dataset_path
        try:
            self.dataset_registry.touch(path)
        except Exception as exc:
            QMessageBox.critical(self, "Unable to select dataset", str(exc))
            self.controls.select_dataset_path(previous)
            return
        if not self._save_dataset_registry():
            self.controls.select_dataset_path(previous)
            return
        self._selected_dataset_path = path
        self.controls.select_dataset_path(path)
        self._clear_dataset_sources()

    def _clear_dataset_sources(self) -> None:
        self._pause()
        self._tum_generation += 1
        self._invalidate_decode_pipeline(clear_cache=True)
        if self._pcd_as_est:
            self.estimation = None
            self.controls.est_path.clear()
        self.gt = None
        self.frame_source = None
        self.pcd_source = None
        self.pcd_cache = None
        self.map_accumulator = None
        self._pcd_as_est = False
        self._pending_pcd_as_est = False
        self._pending_pcd_path = None
        self.decoded_cache = None
        self.synchronizer = None
        self.image_topics = []
        self._pending_topic = None
        self.current_index = 0
        self._source_fps = None
        self._playback_times = np.empty(0, dtype=np.float64)
        self.controls.gt_path.clear()
        self.controls.bag_path.clear()
        self.controls.pcd_path.clear()
        self.controls.set_topics([])
        self.timeline.set_frame_count(0, True)
        self._update_fps_display(0.0)
        self.image_panel.clear()
        self.trajectory_panel.clear_map()
        self.metrics_panel.clear()
        self._rebuild_synchronizer()
        self._update_input_summary()
        if self._selected_dataset_path:
            self.statusBar().showMessage(
                f"Dataset selected: {self._selected_dataset_path}"
            )
        else:
            self.statusBar().showMessage("No dataset selected")

    def _browse_tum(self, kind: str) -> None:
        initial_path = (
            self._dataset_browse_root()
            if kind == "gt"
            else self._existing_file_parent(self.controls.est_path.text())
        )
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Open TUM trajectory",
            initial_path,
            "TUM files (*.tum *.txt);;All files (*)",
        )
        if path:
            if self.controls.changes_deferred:
                field = (
                    self.controls.gt_path
                    if kind == "gt"
                    else self.controls.est_path
                )
                field.setText(path)
            else:
                self._load_tum(path, kind)

    def _load_tum(self, path: str, kind: str) -> None:
        field = self.controls.gt_path if kind == "gt" else self.controls.est_path
        field.setText(path)
        self.statusBar().showMessage(f"Loading {kind} trajectory...")
        generation = self._tum_generation

        def completed(trajectory: TumTrajectory) -> None:
            if generation != self._tum_generation:
                return
            if kind == "gt":
                self.gt = trajectory
            else:
                self.estimation = trajectory
                self._pcd_as_est = False
            self.statusBar().showMessage(f"Loaded {len(trajectory)} poses from {trajectory.source_path}")
            self._rebuild_synchronizer()

        if self.profiler is None:
            load_function = lambda: parse_tum_file(path)
        else:
            load_function = lambda: self.profiler.measure_call(
                "parse_tum_file", parse_tum_file, path
            )
        self._run_worker(load_function, completed)

    def _browse_bag(self) -> None:
        path = QFileDialog.getExistingDirectory(
            self,
            "Open ROS2 bag directory",
            self._dataset_browse_root(),
        )
        if path:
            self.controls.bag_path.setText(path)
            if not self.controls.changes_deferred:
                self._scan_bag()

    def _browse_pcd(self) -> None:
        current = self.controls.pcd_path.text().strip()
        initial = current if current and Path(current).is_dir() else str(Path.home())
        path = QFileDialog.getExistingDirectory(
            self,
            "Open LIO-SAM PCD playback directory",
            initial,
        )
        if path:
            self.controls.pcd_path.setText(path)
            if not self.controls.changes_deferred:
                self._load_pcd_playback()

    def _load_pcd_playback(self) -> None:
        if self._bag_busy:
            return
        path = self.controls.pcd_path.text().strip()
        if not path:
            QMessageBox.warning(
                self,
                "Missing PCD playback",
                "Select a playback directory or its parent output directory first.",
            )
            return
        generation, cancel_event = self._begin_pcd_operation()
        self.statusBar().showMessage("Loading PCD playback index...")

        def operation(report):
            if cancel_event.is_set():
                raise InterruptedError("PCD playback loading was cancelled")
            if self.profiler is None:
                source = load_playback_source(
                    path,
                    progress_callback=report,
                    cancel_callback=cancel_event.is_set,
                )
            else:
                source = self.profiler.measure_call(
                    "load_pcd_playback",
                    load_playback_source,
                    path,
                    progress_callback=report,
                    cancel_callback=cancel_event.is_set,
                )
            if cancel_event.is_set():
                raise InterruptedError("PCD playback loading was cancelled")
            return source

        def completed(source: PcdPlaybackSource) -> None:
            if not self._bag_operation_is_current(generation):
                return
            if cancel_event.is_set():
                self._bag_worker_failed(
                    generation, "PCD playback loading was cancelled", ""
                )
                return
            self._finish_bag_lock(generation)
            self.pcd_source = source
            self.pcd_cache = PcdCloudCache(
                self.controls.pcd_cache_limit.value() * 1024 * 1024
            )
            self.controls.pcd_path.setText(str(source.metadata.root))
            self.controls.finish_pcd_progress(
                len(source.records), source.total_points
            )
            self.trajectory_panel.set_view("xyz")
            self._rebuild_synchronizer()
            count = self._master_count()
            self.current_index = min(self.current_index, max(0, count - 1))
            if count:
                self._set_frame(self.current_index)
            self.statusBar().showMessage(
                f"Loaded {len(source.records)} PCD keyframes "
                f"({source.total_points:,} local feature points)"
            )
            if self._pending_pcd_as_est:
                self._pending_pcd_as_est = False
                self._use_pcd_as_est(confirm=False)

        self._run_worker(
            operation,
            completed,
            failed=lambda message, details: self._bag_worker_failed(
                generation, message, details
            ),
            progress=self.controls.update_pcd_progress,
            progress_aware=True,
        )

    def _browse_custom_types(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Open custom image type mapping",
            self.controls.custom_types_path.text(),
            "TSV files (*.tsv);;All files (*)",
        )
        if path:
            self.controls.custom_types_path.setText(path)
            if (
                not self.controls.changes_deferred
                and self.controls.bag_path.text().strip()
            ):
                self._scan_bag()

    def _load_image_type_registry(self) -> ImageTypeRegistry:
        path = self.controls.custom_types_path.text().strip()
        return ImageTypeRegistry.from_tsv(path) if path else ImageTypeRegistry()

    def _scan_bag(self) -> None:
        if self._bag_busy:
            return
        path = self.controls.bag_path.text().strip()
        if not path:
            QMessageBox.warning(self, "Missing bag", "Select a ROS2 bag directory first.")
            return
        try:
            registry = self._load_image_type_registry()
        except Exception as exc:
            QMessageBox.critical(self, "Invalid custom type TSV", str(exc))
            return
        self.image_type_registry = registry
        self.statusBar().showMessage("Scanning image topics...")
        generation, cancel_event = self._begin_bag_operation(scanning=True)

        def completed(topics) -> None:
            if not self._bag_operation_is_current(generation):
                return
            if cancel_event.is_set():
                self._bag_worker_failed(
                    generation,
                    "Bag loading was cancelled",
                    "",
                )
                return
            self._finish_bag_lock(generation)
            self.controls.finish_bag_scan(sum(item.supported for item in topics))
            supported_topics = [
                ImageTopic(item.name, item.message_type, item.adapter)
                for item in topics
                if item.supported
            ]
            self.image_topics = supported_topics
            self.controls.set_topics(supported_topics)
            self.input_setup_dialog.set_topic_preview(
                path,
                self.controls.custom_types_path.text().strip(),
                topics,
            )
            if not supported_topics:
                QMessageBox.warning(
                    self,
                    "No supported image topic",
                    "No supported image topic found.\nSupported types:\n"
                    "- sensor_msgs/msg/Image\n- sensor_msgs/msg/CompressedImage\n\n"
                    "Add custom ROS2 message mappings with Custom type TSV.",
                )
                self.statusBar().showMessage("No supported image topic found")
                self._start_pending_pcd_load()
                return
            custom_count = len(registry.custom_types)
            suffix = f" using {custom_count} custom type mapping(s)" if custom_count else ""
            self.statusBar().showMessage(f"Found {len(supported_topics)} supported image topic(s){suffix}")
            desired = self._pending_topic
            self._pending_topic = None
            if desired:
                index = self.controls.topic.findText(desired)
                if index < 0:
                    QMessageBox.warning(self, "Image topic not found", f"Image topic does not exist in bag: {desired}")
                    return
                self.controls.topic.setCurrentIndex(index)
                self.input_setup_dialog.set_topic_preview(
                    path, self.controls.custom_types_path.text().strip(), topics
                )
                self._load_selected_topic()

        def scan_operation():
            if cancel_event.is_set():
                raise BagLoadCancelled("Bag loading was cancelled")
            if self.profiler is None:
                topics = scan_bag_topics(path, type_registry=registry)
            else:
                topics = self.profiler.measure_call(
                    "scan_image_topics",
                    scan_bag_topics,
                    path,
                    type_registry=registry,
                )
            if cancel_event.is_set():
                raise BagLoadCancelled("Bag loading was cancelled")
            return topics

        self._run_worker(
            scan_operation,
            completed,
            failed=lambda message, details: self._bag_worker_failed(
                generation, message, details
            ),
        )

    def _load_selected_topic(self) -> None:
        if self._bag_busy:
            return
        topic = self.controls.topic.currentData()
        path = self.controls.bag_path.text().strip()
        if topic is None:
            QMessageBox.warning(self, "Missing image topic", "Scan the bag and select an image topic first.")
            return
        limit = self.controls.preload_limit.value()
        decoded_limit = self.controls.decoded_cache_limit.value()
        self._invalidate_decode_pipeline(clear_cache=True)
        self.frame_source = None
        self.decoded_cache = None
        self.synchronizer = None
        self.current_index = 0
        self._source_fps = None
        self._playback_times = np.empty(0, dtype=np.float64)
        self._rebuild_synchronizer()
        generation, cancel_event = self._begin_bag_operation(scanning=False)
        self.statusBar().showMessage("Building image frame index...")

        def completed(source: BagFrameSource) -> None:
            if not self._bag_operation_is_current(generation):
                return
            if cancel_event.is_set():
                self._bag_worker_failed(
                    generation,
                    "Bag loading was cancelled",
                    "",
                )
                return
            self._finish_bag_lock(generation)
            self.controls.finish_bag_progress(
                source.summary.frame_count, source.summary.total_payload_bytes
            )
            self.frame_source = source
            self.decoded_cache = DecodedFrameCache(
                max_bytes=decoded_limit * 1024 * 1024
            )
            self.timeline.set_frame_count(len(source), source.full_seek_available)
            self._source_fps = estimate_source_fps(
                np.asarray([record.timestamp for record in source.records], dtype=np.float64)
            )
            self._update_fps_display(0.0)
            if source.summary.warning:
                QMessageBox.warning(self, "Memory limit applied", source.summary.warning)
                self.statusBar().showMessage(source.summary.warning)
            else:
                size_mb = source.summary.total_payload_bytes / (1024 * 1024)
                self.statusBar().showMessage(f"Loaded {len(source)} image frames ({size_mb:.1f} MB serialized)")
            self._rebuild_synchronizer()
            self._set_frame(0)
            self._start_pending_pcd_load()

        def failed(message: str, details: str) -> None:
            self._bag_worker_failed(generation, message, details)

        def normal_build(report):
            return build_frame_source(
                path,
                topic,
                limit,
                progress_callback=report,
                type_registry=self.image_type_registry,
                cancel_callback=cancel_event.is_set,
            )

        def detailed_build(report, clock_ns, record_frame):
            return build_frame_source_profiled(
                path,
                topic,
                limit,
                progress_callback=report,
                type_registry=self.image_type_registry,
                clock_ns=clock_ns,
                frame_timing_callback=record_frame,
                cancel_callback=cancel_event.is_set,
            )

        if self.profiler is None:
            build_function = normal_build
        else:
            build_function = lambda report: self.profiler.measure_build_frame_source(
                normal_call=lambda: normal_build(report),
                detailed_call=lambda clock_ns, record_frame: detailed_build(
                    report, clock_ns, record_frame
                ),
                bag_path=path,
                topic=topic.name,
            )

        self._run_worker(
            build_function,
            completed,
            failed=failed,
            progress=self.controls.update_bag_progress,
            progress_aware=True,
        )

    def _settings_changed(self) -> None:
        self._rebuild_synchronizer()
        if self.synchronizer is not None and self._master_count():
            self._set_frame(self.current_index)

    def _appearance_changed(self) -> None:
        self.statusBar().showMessage("Trajectory appearance updated", 2000)

    def _start_pending_pcd_load(self) -> None:
        if not self._pending_pcd_path:
            return
        path = self._pending_pcd_path
        self._pending_pcd_path = None
        self.controls.pcd_path.setText(path)
        QTimer.singleShot(0, self._load_pcd_playback)

    def _master_count(self) -> int:
        if self.frame_source is not None:
            return len(self.frame_source)
        if self.pcd_source is not None:
            return len(self.pcd_source.records)
        return 0

    def _master_full_seek(self) -> bool:
        if self.frame_source is not None:
            return self.frame_source.full_seek_available
        return self.pcd_source is not None

    def _master_timestamps(self) -> np.ndarray:
        if self.frame_source is not None:
            return np.asarray(
                [record.timestamp for record in self.frame_source.records],
                dtype=np.float64,
            )
        if self.pcd_source is not None:
            return self.pcd_source.timestamps
        return np.empty(0, dtype=np.float64)

    def _configure_map_accumulator(self) -> None:
        self._map_generation += 1
        self._map_desired_keyframe = -1
        self._map_displayed_keyframe = -2
        self._awaiting_map_keyframe = None
        self._pcd_prefetch_generation += 1
        self.trajectory_panel.clear_map()
        if self.pcd_source is None or self.synchronizer is None:
            self.map_accumulator = None
            return
        max_bytes = self.controls.pcd_cache_limit.value() * 1024 * 1024
        if self.pcd_cache is None or self.pcd_cache.max_bytes != max_bytes:
            self.pcd_cache = PcdCloudCache(max_bytes)
        self.map_accumulator = MapAccumulator(
            self.pcd_source,
            self.pcd_cache,
            quality=self.trajectory_panel.map_quality_value(),
            max_points=self._map_max_points,
            alignment=self.synchronizer.pcd_alignment,
            measure_keyframe=(
                None
                if self.profiler is None
                else lambda function: self.profiler.measure_call(
                    "pcd_keyframe_transform", function
                )
            ),
        )

    def _rebuild_synchronizer(self) -> None:
        master_timestamps = self._master_timestamps()
        pcd_trajectory = (
            None if self.pcd_source is None else self.pcd_source.as_trajectory()
        )
        try:
            synchronizer_kwargs = {
                "image_timestamps": master_timestamps,
                "gt": self.gt,
                "estimation": self.estimation,
                "sync_mode": self.controls.sync_mode.currentText(),
                "alignment": self.controls.alignment.currentText(),
                "max_time_diff": self.controls.max_time_diff.value(),
                "gt_offset": self.controls.gt_offset.value(),
                "estimation_offset": self.controls.estimation_offset.value(),
                "image_offset": (
                    self.controls.image_offset.value()
                    if self.frame_source is not None
                    else self.controls.pcd_offset.value()
                ),
                "pcd": pcd_trajectory,
                "pcd_offset": self.controls.pcd_offset.value(),
            }
            if self.profiler is None:
                self.synchronizer = Synchronizer(**synchronizer_kwargs)
            else:
                self.synchronizer = self.profiler.measure_call(
                    "synchronizer_construction",
                    Synchronizer,
                    **synchronizer_kwargs,
                )
        except Exception as exc:
            self.synchronizer = None
            self.trajectory_panel.set_full_trajectories(
                None if self.gt is None else self.gt.positions,
                None if self.estimation is None else self.estimation.positions,
            )
            QMessageBox.critical(self, "Synchronization error", str(exc))
            return
        self.trajectory_panel.set_full_trajectories(
            None if self.gt is None else self.gt.positions,
            None if self.estimation is None else self.synchronizer.estimation_positions,
        )
        self._playback_times = monotonic_playback_times(
            self.synchronizer.image_sync_times
        )
        self._source_fps = estimate_source_fps(master_timestamps)
        self.timeline.set_frame_count(
            self._master_count(), self._master_full_seek()
        )
        self._update_fps_display(0.0)
        self._configure_map_accumulator()
        status_messages = []
        if self.synchronizer.se3_alignment is not None:
            status_messages.append(
                f"EVO-style SE(3) alignment: {self.synchronizer.se3_alignment.matched_pairs} associated poses"
            )
        if self.synchronizer.pcd_se3_alignment is not None:
            status_messages.append(
                "PCD EVO-style SE(3) alignment: "
                f"{self.synchronizer.pcd_se3_alignment.matched_pairs} associated poses"
            )
        if self._master_count() and self.controls.sync_mode.currentText() == "auto":
            if self.synchronizer.resolved_mode == "relative":
                status_messages.append("Absolute ranges do not overlap; auto selected relative time")
            else:
                status_messages.append("Auto synchronization selected absolute time")
        if status_messages:
            self.statusBar().showMessage("; ".join(status_messages))
        self._update_input_summary()

    def _request_map_for_frame(self, frame_index: int) -> None:
        if self.synchronizer is None or self.map_accumulator is None:
            return
        target = self.synchronizer.pcd_keyframe_at(frame_index)
        if target == self._map_displayed_keyframe:
            return
        self._map_desired_keyframe = target
        self._map_generation += 1
        if self._playing and not self._uses_realtime_skip():
            self._awaiting_map_keyframe = target
        if self._map_active_generation is None:
            self._start_map_worker()

    def _start_map_worker(self) -> None:
        if self.map_accumulator is None or self._map_active_generation is not None:
            return
        generation = self._map_generation
        target = self._map_desired_keyframe
        accumulator = self.map_accumulator
        self._map_active_generation = generation

        def operation():
            cancelled = lambda: (
                self._closing
                or generation != self._map_generation
                or accumulator is not self.map_accumulator
            )
            if self.profiler is None:
                return accumulator.seek(target, cancelled=cancelled)
            return self.profiler.measure_call(
                "map_rebuild",
                accumulator.seek,
                target,
                cancelled=cancelled,
            )

        def completed(snapshot: MapSnapshot) -> None:
            if self._map_active_generation == generation:
                self._map_active_generation = None
            if (
                self._closing
                or generation != self._map_generation
                or accumulator is not self.map_accumulator
            ):
                self._start_map_worker()
                return
            self._map_displayed_keyframe = snapshot.keyframe_index
            self.trajectory_panel.set_map_snapshot(
                snapshot.corner,
                snapshot.surf,
                snapshot.trajectory,
                keyframe_index=snapshot.keyframe_index,
                voxel_size=snapshot.voxel_size,
            )
            if self._awaiting_map_keyframe == snapshot.keyframe_index:
                self._awaiting_map_keyframe = None
            if self.frame_source is None:
                self._record_displayed_frame()
            self.statusBar().showMessage(
                f"PCD map: keyframe {snapshot.keyframe_index + 1} / "
                f"{len(self.pcd_source.records) if self.pcd_source else 0}, "
                f"{len(snapshot.corner) + len(snapshot.surf):,} displayed points"
            )
            self._prefetch_pcd(snapshot.keyframe_index)
            if self._playing:
                self._schedule_next()
            if self._map_desired_keyframe != snapshot.keyframe_index:
                self._start_map_worker()

        def failed(message: str, details: str) -> None:
            if self._map_active_generation == generation:
                self._map_active_generation = None
            cancelled = (
                generation != self._map_generation
                or "cancelled" in message.lower()
                or "cancelled" in details.lower()
            )
            if cancelled:
                self._start_map_worker()
                return
            self._awaiting_map_keyframe = None
            self._pause()
            LOGGER.error("Unable to rebuild PCD map:\n%s", details)
            if self._recording_run is not None:
                self._abort_recording(message)
                return
            QMessageBox.critical(self, "PCD map failed", message)

        self._run_worker(operation, completed, failed=failed)

    def _prefetch_pcd(self, keyframe_index: int) -> None:
        if self.pcd_source is None or self.pcd_cache is None:
            return
        self._pcd_prefetch_generation += 1
        generation = self._pcd_prefetch_generation
        source = self.pcd_source
        cache = self.pcd_cache
        stop = min(len(source.records), keyframe_index + 9)

        def operation():
            for index in range(keyframe_index + 1, stop):
                if generation != self._pcd_prefetch_generation or self._closing:
                    return
                record = source.records[index]
                for layer, path in (
                    ("corner", record.corner_path),
                    ("surf", record.surf_path),
                ):
                    key = (index, layer)
                    if cache.get(key) is None:
                        cache.put(key, read_pcd(path))

        self._run_worker(
            operation,
            lambda _value: None,
            failed=lambda _message, _details: None,
        )

    def _map_settings_changed(self) -> None:
        self._pause()
        self._configure_map_accumulator()
        if self._master_count():
            self._request_map_for_frame(self.current_index)

    def _use_pcd_as_est(self, confirm: bool = True) -> None:
        if self.pcd_source is None:
            return
        if confirm and self.estimation is not None and not self._pcd_as_est:
            answer = QMessageBox.question(
                self,
                "Replace estimation",
                "Replace the currently loaded Estimation trajectory with "
                "the LIO-SAM playback keyframe poses?",
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.estimation = self.pcd_source.as_trajectory()
        self._pcd_as_est = True
        self.controls.est_path.clear()
        self._rebuild_synchronizer()
        if self._master_count():
            self._set_frame(self.current_index)
        self.statusBar().showMessage(
            "LIO-SAM playback keyframe poses are now used as Estimation"
        )

    def _set_frame(self, index: int) -> None:
        count = self._master_count()
        if count == 0:
            return
        index = max(0, min(int(index), count - 1))
        self.current_index = index
        self._update_sync_views(index)
        if self.frame_source is not None:
            self._request_image(index)
        self._request_map_for_frame(index)

    def _update_sync_views(self, index: int) -> None:
        if self.synchronizer is None or self._master_count() == 0:
            return
        result = self.synchronizer.frame_result(index)
        gt_history, est_history = self.synchronizer.histories(index)
        self.trajectory_panel.set_frame(
            gt_history,
            est_history,
            result.gt.position,
            result.estimation.position,
        )
        self.metrics_panel.update_metrics(
            result,
            self.synchronizer.statistics_up_to(index),
            bool(self.gt and self.gt.is_position_only),
            self.synchronizer.resolved_mode,
        )
        self.timeline.update_frame(
            index, self._master_count(), result.image_sync_time
        )

    def _request_image(self, index: int) -> None:
        if self.frame_source is None or self.decoded_cache is None:
            return
        self._desired_image_index = index
        cached = self.decoded_cache.get(index)
        if cached is not None:
            self._display_image(index, cached)
            self._schedule_prefetch(index)
            return
        failure = self._decode_failures.get(index)
        if failure is not None:
            self._show_decode_failure(index, *failure)
            return
        self._queue_decode(index, priority=0)
        self._schedule_prefetch(index)

    def _decode_worker_limit(self) -> int:
        if self.frame_source is None:
            return 1
        return 3 if self.frame_source.full_seek_available else 1

    def _decode_job_limit(self) -> int:
        return 6 if self._decode_worker_limit() > 1 else 1

    def _queue_decode(self, index: int, priority: int) -> None:
        if self.frame_source is None or self.decoded_cache is None:
            return
        if index < 0 or index >= len(self.frame_source):
            return
        if self.decoded_cache.get(index) is not None or index in self._decode_pending:
            return
        if index in self._decode_failures:
            return
        if len(self._decode_pending) >= self._decode_job_limit():
            if priority != 0:
                return
            replacement = next(
                (
                    item
                    for item in reversed(self._decode_queue)
                    if item[0] > priority
                ),
                None,
            )
            if replacement is None:
                return
            self._decode_queue.remove(replacement)
            self._decode_pending.discard(replacement[1])
        self._decode_pending.add(index)
        self._decode_queue.append((priority, index))
        self._decode_queue.sort()
        self._pump_decode_queue()

    def _pump_decode_queue(self) -> None:
        generation = self._decode_generation
        active = self._decode_active.get(generation, 0)
        while (
            self._decode_queue
            and active < self._decode_worker_limit()
            and self.frame_source is not None
        ):
            _, index = self._decode_queue.pop(0)
            source = self.frame_source
            record = source.records[index]
            preview_scale = self.timeline.preview_scale_value()
            active += 1
            self._decode_active[generation] = active

            def load_and_decode(
                source=source,
                record=record,
                frame_index=index,
                scale=preview_scale,
            ):
                payload = source.get_serialized(frame_index)
                if self.profiler is None:
                    image = decode_image(
                        record,
                        payload,
                        source.adapter,
                        preview_scale=scale,
                    )
                else:
                    image = self.profiler.measure_call(
                        "decode_image",
                        decode_image,
                        record,
                        payload,
                        source.adapter,
                        preview_scale=scale,
                    )
                return frame_index, image

            self._run_worker(
                load_and_decode,
                lambda value, gen=generation: self._decode_completed(gen, value),
                failed=lambda message, details, gen=generation, frame=index: self._decode_failed(
                    gen, frame, message, details
                ),
            )

    def _decode_worker_finished(self, generation: int) -> None:
        active = max(0, self._decode_active.get(generation, 1) - 1)
        if active:
            self._decode_active[generation] = active
        else:
            self._decode_active.pop(generation, None)

    def _decode_completed(self, generation: int, value) -> None:
        self._decode_worker_finished(generation)
        if self._closing or generation != self._decode_generation:
            return
        frame_index, image = value
        self._decode_pending.discard(frame_index)
        if self.decoded_cache is not None:
            self.decoded_cache.put(frame_index, image)
        if frame_index == self.current_index and frame_index == self._desired_image_index:
            self._display_image(frame_index, image)
        self._schedule_prefetch(self.current_index)
        self._pump_decode_queue()

    def _decode_failed(
        self,
        generation: int,
        frame_index: int,
        message: str,
        details: str,
    ) -> None:
        self._decode_worker_finished(generation)
        if self._closing or generation != self._decode_generation:
            return
        self._decode_pending.discard(frame_index)
        self._decode_failures[frame_index] = (message, details)
        if frame_index == self.current_index and frame_index == self._desired_image_index:
            self._show_decode_failure(frame_index, message, details)
        self._pump_decode_queue()

    def _show_decode_failure(
        self,
        frame_index: int,
        message: str,
        details: str,
    ) -> None:
        LOGGER.error("Unable to decode frame %d:\n%s", frame_index, details)
        self._pause()
        self.image_panel.show_error(f"Unable to decode frame {frame_index + 1}")
        QMessageBox.critical(self, "Image decode failed", message)

    def _display_image(self, frame_index: int, image: np.ndarray) -> None:
        if frame_index != self.current_index:
            return
        self.image_panel.set_image(image)
        self._record_displayed_frame()
        if self._awaiting_display_index == frame_index:
            self._awaiting_display_index = None
            self._schedule_next()

    def _schedule_prefetch(self, index: int) -> None:
        if self.frame_source is None or self.decoded_cache is None:
            return
        if index >= len(self.frame_source) - 1:
            return
        if not self.frame_source.full_seek_available:
            self._queue_decode(index + 1, priority=1)
            return
        if len(self._playback_times) == len(self.frame_source):
            end_time = float(self._playback_times[index]) + 2.0
            stop = int(
                np.searchsorted(self._playback_times, end_time, side="right")
            )
        else:
            stop = min(len(self.frame_source), index + 61)
        for frame_index in range(index + 1, min(stop, len(self.frame_source))):
            self._queue_decode(frame_index, priority=1)
            if len(self._decode_pending) >= self._decode_job_limit():
                break

    def _last_frame(self) -> None:
        if self._master_count() and self._master_full_seek():
            self._set_frame(self._master_count() - 1)

    def _target_fps(self) -> float | None:
        return target_playback_fps(
            self._source_fps,
            self.timeline.playback_mode_value(),
            self.timeline.rate.value(),
            self.timeline.fps_limit.value(),
        )

    def _update_fps_display(self, actual_fps: float) -> None:
        mode = self.timeline.playback_mode_value()
        screen = self.screen()
        display_hz = float(screen.refreshRate()) if screen is not None else 0.0
        self.timeline.set_fps(
            self._source_fps,
            actual_fps,
            target_fps=self._target_fps(),
            target_is_max=mode == "max",
            display_hz=(
                display_hz
                if np.isfinite(display_hz) and display_hz > 0.0
                else None
            ),
        )

    def _toggle_playback(self) -> None:
        if self._playing:
            self._pause()
            return
        count = self._master_count()
        if count == 0:
            return
        if self.current_index >= count - 1:
            self._set_frame(0)
            if (
                self.frame_source is not None
                and not self.frame_source.full_seek_available
            ):
                self.frame_source.reset_stream()
        self._playing = True
        if (
            self.map_accumulator is not None
            and self._map_displayed_keyframe != self._map_desired_keyframe
        ):
            self._awaiting_map_keyframe = self._map_desired_keyframe
        self._fps_tracker.reset()
        self._update_fps_display(0.0)
        self.timeline.set_playing(True)
        self.image_panel.set_playing(True)
        self._reset_playback_anchor()
        self._schedule_next()

    def _pause(self) -> None:
        self._playing = False
        self.timer.stop()
        self._awaiting_display_index = None
        self._awaiting_map_keyframe = None
        self._fps_tracker.reset()
        self._update_fps_display(0.0)
        self.timeline.set_playing(False)
        self.image_panel.set_playing(False)

    def _record_displayed_frame(self) -> None:
        if self._playing:
            self._update_fps_display(self._fps_tracker.record_frame())

    def _reset_playback_anchor(self) -> None:
        self._playback_anchor_index = self.current_index
        self._playback_anchor_ns = time.perf_counter_ns()

    def _uses_realtime_skip(self) -> bool:
        return (
            self.timeline.playback_mode_value() == "speed"
            and self.timeline.frame_policy_value() == "realtime-skip"
        )

    def _schedule_next(self) -> None:
        if not self._playing or self.synchronizer is None:
            return
        if self._uses_realtime_skip():
            self._schedule_realtime_tick()
            return
        if (
            self._awaiting_display_index is not None
            or self._awaiting_map_keyframe is not None
        ):
            return
        if self.current_index >= self._master_count() - 1:
            self.timer.start(0)
            return
        interval = playback_interval_ms(
            float(self._playback_times[self.current_index]),
            float(self._playback_times[self.current_index + 1]),
            self.timeline.playback_mode_value(),
            self.timeline.rate.value(),
            self.timeline.fps_limit.value(),
        )
        self.timer.start(interval)

    def _schedule_realtime_tick(self) -> None:
        if not self._playing:
            return
        if self.current_index >= self._master_count() - 1:
            self.timer.start(0)
            return
        elapsed = (time.perf_counter_ns() - self._playback_anchor_ns) * 1e-9
        due = (
            float(self._playback_times[self.current_index + 1])
            - float(self._playback_times[self._playback_anchor_index])
        ) / self.timeline.rate.value()
        self.timer.start(max(0, min(1000, round((due - elapsed) * 1000.0))))

    def _advance_playback(self) -> None:
        if not self._playing:
            return
        if self.current_index >= self._master_count() - 1:
            if not self.timeline.loop.isChecked():
                self._pause()
                return
            if (
                self.frame_source is not None
                and not self.frame_source.full_seek_available
            ):
                self.frame_source.reset_stream()
            self._set_frame(0)
            self._reset_playback_anchor()
            self._schedule_next()
            return
        if self._uses_realtime_skip():
            elapsed = (time.perf_counter_ns() - self._playback_anchor_ns) * 1e-9
            target = realtime_target_index(
                self._playback_times,
                self._playback_anchor_index,
                elapsed,
                self.timeline.rate.value(),
            )
            self._set_frame(max(self.current_index + 1, target))
            self._schedule_next()
            return
        next_index = self.current_index + 1
        if self.frame_source is not None:
            self._awaiting_display_index = next_index
        self._set_frame(next_index)

    def _playback_settings_changed(self) -> None:
        self._update_fps_display(0.0 if not self._playing else self._fps_tracker.current_fps())
        if self._playing:
            self.timer.stop()
            self._awaiting_display_index = None
            self._reset_playback_anchor()
            self._schedule_next()

    def _preview_scale_changed(self, _scale: str) -> None:
        self._pause()
        self._invalidate_decode_pipeline(clear_cache=True)
        if self.frame_source is not None:
            self._request_image(self.current_index)

    def _open_recording_dialog(self) -> None:
        if self._recording_run is not None or self._bag_busy:
            return
        if self.synchronizer is None or self._master_count() == 0:
            QMessageBox.warning(
                self, "Nothing to record", "Load a trajectory or PCD timeline first."
            )
            return
        if not self.trajectory_panel.is_3d_view():
            QMessageBox.warning(
                self,
                "3D view required",
                "Select Free 3D, Top, or Third before starting a recording.",
            )
            return
        executable = ffmpeg_path()
        if executable is None:
            QMessageBox.warning(
                self,
                "FFmpeg is unavailable",
                "3D recording requires FFmpeg. Run ./install_dependencies.sh first.",
            )
            return
        width, height = self.trajectory_panel.recording_frame_size()
        dialog = RecordingDialog(
            width,
            height,
            self.current_index,
            parent=self,
        )
        def update_recording_frame_size(
            view_id: str,
            next_width: int,
            next_height: int,
        ) -> None:
            if view_id == "trajectory":
                dialog.set_frame_size(next_width, next_height)

        self.view_manager.viewSizeChanged.connect(
            update_recording_frame_size
        )
        try:
            accepted = dialog.exec()
        finally:
            self.view_manager.viewSizeChanged.disconnect(
                update_recording_frame_size
            )
        if not accepted:
            return
        try:
            settings = dialog.settings()
        except Exception as exc:
            QMessageBox.warning(self, "Invalid recording settings", str(exc))
            return
        if settings.output_path.exists():
            answer = QMessageBox.question(
                self,
                "Replace video",
                f"Replace the existing video?\n{settings.output_path}",
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self._start_recording(settings, executable)

    def _start_recording(
        self,
        settings: RecordingSettings,
        executable: str,
    ) -> None:
        self._pause()
        start_index = (
            0 if settings.range_mode == "full" else self.current_index
        )
        end_index = self._master_count() - 1
        start_time = float(self._playback_times[start_index])
        end_time = float(self._playback_times[end_index])
        total_frames = recording_frame_count(
            start_time,
            end_time,
            settings.fps,
            settings.playback_speed,
        )
        writer = FfmpegVideoWriter(settings, executable=executable)
        try:
            writer.start()
        except Exception as exc:
            QMessageBox.critical(self, "Unable to start recording", str(exc))
            return
        appearance = self.trajectory_panel.appearance_snapshot()
        lock_state = self.trajectory_panel.begin_recording_lock(
            settings.camera_mode
        )
        camera = self.trajectory_panel.camera_snapshot()
        progress = QProgressDialog(
            "Preparing 3D recording...",
            "Cancel",
            0,
            total_frames,
            self,
        )
        progress.setWindowTitle("Recording 3D playback")
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        progress.canceled.connect(self._cancel_recording)
        progress.setValue(0)
        self._recording_run = RecordingRun(
            settings=settings,
            writer=writer,
            start_index=start_index,
            end_index=end_index,
            total_frames=total_frames,
            original_index=self.current_index,
            camera=camera,
            appearance=appearance,
            lock_state=lock_state,
            progress=progress,
        )
        self._set_recording_busy(True)
        self.statusBar().showMessage(
            f"Recording {total_frames:,} frames to {settings.output_path}"
        )
        self.recording_timer.start(0)

    def _set_recording_busy(self, busy: bool) -> None:
        self.view_manager.set_locked("trajectory", busy)
        for widget in (
            self.controls,
            self.input_summary,
            self.image_panel,
            self.metrics_panel,
            self.timeline,
        ):
            widget.setEnabled(not busy)
        for action in (
            self.open_session_action,
            self.save_session_action,
            self.save_session_as_action,
            self.record_3d_action,
            self.about_action,
        ):
            action.setEnabled(not busy)
        self.cancel_recording_action.setEnabled(busy)

    def _recording_source_index(self, run: RecordingRun) -> int:
        return recording_source_index(
            self._playback_times,
            run.start_index,
            run.end_index,
            run.next_frame,
            run.total_frames,
            run.settings.fps,
            run.settings.playback_speed,
        )

    def _recording_tick(self) -> None:
        run = self._recording_run
        if run is None:
            return
        if run.cancelled:
            if run.writer.done:
                if run.failure:
                    self._finish_recording(error=run.failure)
                else:
                    self._finish_recording(cancelled=True)
            else:
                self.recording_timer.start(20)
            return
        if run.writer.done and run.writer.error:
            self._finish_recording(error=run.writer.error)
            return
        if run.finishing:
            if run.writer.done:
                if run.writer.error:
                    self._finish_recording(error=run.writer.error)
                else:
                    self._finish_recording()
            else:
                run.progress.setLabelText("Finalizing MP4...")
                self.recording_timer.start(20)
            return
        if run.next_frame >= run.total_frames:
            run.finishing = True
            run.writer.request_finish()
            self.recording_timer.start(20)
            return
        if run.writer.pending_frames >= run.writer.queue_frames:
            run.progress.setLabelText(
                f"Encoding frame {run.next_frame:,} / {run.total_frames:,}"
            )
            self.recording_timer.start(5)
            return
        if run.prepared_frame != run.next_frame:
            source_index = self._recording_source_index(run)
            run.prepared_frame = run.next_frame
            run.prepared_source_index = source_index
            self.current_index = source_index
            self._update_sync_views(source_index)
        source_index = run.prepared_source_index
        if self.map_accumulator is not None and self.synchronizer is not None:
            target = self.synchronizer.pcd_keyframe_at(source_index)
            if target != self._map_displayed_keyframe:
                if target != self._map_desired_keyframe:
                    self._request_map_for_frame(source_index)
                elif self._map_active_generation is None:
                    self._start_map_worker()
                run.progress.setLabelText(
                    f"Building map for frame {run.next_frame + 1:,} / "
                    f"{run.total_frames:,}"
                )
                self.recording_timer.start(10)
                return
        QTimer.singleShot(0, self._capture_recording_frame)

    def _capture_recording_frame(self) -> None:
        run = self._recording_run
        if run is None or run.cancelled or run.finishing:
            return
        try:
            image = self.trajectory_panel.capture_3d_image(
                run.settings.width,
                run.settings.height,
            )
            if run.settings.show_overlay:
                overlay_bounds = self._recording_overlay_rect(
                    image.width(),
                    image.height(),
                    self.trajectory_panel.legend_rect_for_image(
                        image.width(),
                        image.height(),
                    ),
                )
                painter = QPainter(image)
                try:
                    painter.fillRect(
                        overlay_bounds,
                        QColor(0, 0, 0, 170),
                    )
                    painter.setPen(QColor("#ffffff"))
                    sync_time = float(
                        self._playback_times[run.prepared_source_index]
                    )
                    painter.drawText(
                        overlay_bounds.left() + 10,
                        overlay_bounds.top() + 25,
                        f"Frame {run.prepared_source_index + 1}  "
                        f"Time {sync_time:.6f} s",
                    )
                finally:
                    painter.end()
            frame = bytes(image.constBits()[: image.sizeInBytes()])
            submitted = run.writer.try_submit(frame)
        except Exception as exc:
            self._abort_recording(str(exc))
            return
        if not submitted:
            self.recording_timer.start(5)
            return
        run.next_frame += 1
        run.prepared_frame = -1
        run.prepared_source_index = -1
        run.progress.setValue(run.next_frame)
        run.progress.setLabelText(
            f"Rendered {run.next_frame:,} / {run.total_frames:,} frames "
            f"(encoder queue {run.writer.pending_frames}/{run.writer.queue_frames})"
        )
        self.recording_timer.start(0)

    @staticmethod
    def _recording_overlay_rect(
        image_width: int,
        image_height: int,
        legend_bounds: QRect,
    ) -> QRect:
        margin = 12
        height = 38
        width = max(1, min(int(image_width) - margin * 2, 430))
        candidates = [
            QRect(margin, margin, width, height),
        ]
        if not legend_bounds.isNull():
            candidates.append(
                QRect(
                    margin,
                    legend_bounds.bottom() + margin,
                    width,
                    height,
                )
            )
        candidates.extend(
            (
                QRect(
                    max(margin, int(image_width) - width - margin),
                    margin,
                    width,
                    height,
                ),
                QRect(
                    margin,
                    max(margin, int(image_height) - height - margin),
                    width,
                    height,
                ),
                QRect(
                    max(margin, int(image_width) - width - margin),
                    max(margin, int(image_height) - height - margin),
                    width,
                    height,
                ),
            )
        )
        canvas = QRect(0, 0, int(image_width), int(image_height))
        for candidate in candidates:
            if canvas.contains(candidate) and (
                legend_bounds.isNull()
                or not legend_bounds.intersects(candidate)
            ):
                return candidate
        return candidates[0]

    def _abort_recording(self, message: str) -> None:
        run = self._recording_run
        if run is None:
            return
        run.failure = message
        run.cancelled = True
        run.progress.setLabelText("Stopping failed recording...")
        run.progress.setCancelButton(None)
        run.writer.cancel()
        self.recording_timer.start(20)

    def _cancel_recording(self) -> None:
        run = self._recording_run
        if run is None or run.cancelled:
            return
        run.cancelled = True
        run.progress.setLabelText("Cancelling recording...")
        run.progress.setCancelButton(None)
        run.writer.cancel()
        self.recording_timer.start(20)

    def _finish_recording(
        self,
        cancelled: bool = False,
        error: str | None = None,
    ) -> None:
        run = self._recording_run
        if run is None:
            return
        self.recording_timer.stop()
        run.progress.close()
        self.trajectory_panel.end_recording_lock(run.lock_state)
        self._recording_run = None
        self._set_recording_busy(False)
        if self._master_count():
            self._set_frame(min(run.original_index, self._master_count() - 1))
        if cancelled:
            self.statusBar().showMessage("3D recording cancelled")
            return
        if error:
            self.statusBar().showMessage("3D recording failed")
            if not self._closing:
                QMessageBox.critical(self, "3D recording failed", error)
            return
        metadata = {
            "video": settings_to_dict(run.settings),
            "frames_written": run.writer.frames_written,
            "timeline": {
                "start_index": run.start_index,
                "end_index": run.end_index,
                "start_sync_time": float(self._playback_times[run.start_index]),
                "end_sync_time": float(self._playback_times[run.end_index]),
            },
            "camera": run.camera,
            "appearance": run.appearance,
        }
        try:
            metadata_path = write_recording_metadata(
                run.settings.output_path,
                metadata,
            )
        except Exception as exc:
            LOGGER.error("Unable to write recording metadata: %s", exc)
            metadata_path = None
        self.statusBar().showMessage(
            f"Saved 3D recording: {run.settings.output_path}"
        )
        if not self._closing:
            message = f"Saved video:\n{run.settings.output_path}"
            if metadata_path is not None:
                message += f"\n\nMetadata:\n{metadata_path}"
            QMessageBox.information(self, "3D recording complete", message)

    def _current_session(self) -> SessionConfig:
        return SessionConfig(
            gt=self.controls.gt_path.text().strip() or None,
            estimation=self.controls.est_path.text().strip() or None,
            bag=self.controls.bag_path.text().strip() or None,
            image_topic=self.controls.topic.currentText() or None,
            custom_image_types=self.controls.custom_types_path.text().strip() or None,
            pcd_playback=self.controls.pcd_path.text().strip() or None,
            sync_mode=self.controls.sync_mode.currentText(),
            max_time_diff=self.controls.max_time_diff.value(),
            gt_offset=self.controls.gt_offset.value(),
            estimation_offset=self.controls.estimation_offset.value(),
            image_offset=self.controls.image_offset.value(),
            pcd_offset=self.controls.pcd_offset.value(),
            alignment=self.controls.alignment.currentText(),
            trajectory_view=self.trajectory_panel.current_view,
            display_frame=self.trajectory_panel.display_frame_value(),
            follow_enabled=self.trajectory_panel.follow_enabled(),
            follow_target=self.trajectory_panel.follow_target_value(),
            gt_color=self.trajectory_panel.color_value("gt"),
            estimation_color=self.trajectory_panel.color_value("estimation"),
            gt_line_style=self.trajectory_panel.line_style_value("gt"),
            estimation_line_style=self.trajectory_panel.line_style_value("estimation"),
            gt_line_width=self.trajectory_panel.line_width_value("gt"),
            estimation_line_width=self.trajectory_panel.line_width_value("estimation"),
            playback_mode=self.timeline.playback_mode_value(),
            playback_rate=self.timeline.rate.value(),
            playback_fps=float(self.timeline.fps_limit.value()),
            frame_policy=self.timeline.frame_policy_value(),
            preview_scale=self.timeline.preview_scale_value(),
            loop=self.timeline.loop.isChecked(),
            preload_limit_mb=self.controls.preload_limit.value(),
            decoded_cache_limit_mb=self.controls.decoded_cache_limit.value(),
            pcd_cache_limit_mb=self.controls.pcd_cache_limit.value(),
            map_quality=self.trajectory_panel.map_quality_value(),
            map_max_points=self._map_max_points,
            map_point_size=self.trajectory_panel.map_point_size.value(),
            show_corner=self.trajectory_panel.show_corner.isChecked(),
            show_surf=self.trajectory_panel.show_surf.isChecked(),
            show_lio_trajectory=self.trajectory_panel.show_lio_trajectory.isChecked(),
            pcd_as_est=self._pcd_as_est,
            corner_color=self.trajectory_panel.color_value("corner"),
            surf_color=self.trajectory_panel.color_value("surf"),
            scene_background_color=self.trajectory_panel.scene_settings().background_color,
            scene_grid_color=self.trajectory_panel.scene_settings().grid_color,
            scene_grid_alpha=self.trajectory_panel.scene_settings().grid_alpha,
            scene_grid_spacing=self.trajectory_panel.scene_settings().grid_spacing,
            scene_grid_plane=self.trajectory_panel.scene_settings().grid_plane,
            scene_grid_offset=self.trajectory_panel.scene_settings().grid_offset,
            legend_enabled=self.trajectory_panel.scene_settings().legend_enabled,
            legend_position=self.trajectory_panel.scene_settings().legend_position,
        )

    def _open_session_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Open session", "", "YAML files (*.yaml *.yml)")
        if path:
            self._open_session(path)

    def _open_session(self, path: str) -> None:
        try:
            config = load_session(path)
            self._validate_session_paths(config)
        except Exception as exc:
            QMessageBox.critical(self, "Unable to open session", str(exc))
            return
        self._session_path = Path(path).resolve()
        self._apply_session(config)

    @staticmethod
    def _validate_session_paths(config: SessionConfig) -> None:
        for label, value in (("GT", config.gt), ("Estimation", config.estimation)):
            if value and not Path(value).expanduser().is_file():
                raise FileNotFoundError(f"{label} file does not exist: {value}")
        if config.bag and not Path(config.bag).expanduser().is_dir():
            raise FileNotFoundError(f"Bag directory does not exist: {config.bag}")
        if config.custom_image_types and not Path(config.custom_image_types).expanduser().is_file():
            raise FileNotFoundError(
                f"Custom image type TSV does not exist: {config.custom_image_types}"
            )
        if config.pcd_playback and not Path(config.pcd_playback).expanduser().is_dir():
            raise FileNotFoundError(
                f"PCD playback directory does not exist: {config.pcd_playback}"
            )

    def _apply_session(self, config: SessionConfig) -> None:
        self.controls.sync_mode.setCurrentText(config.sync_mode)
        self.controls.alignment.setCurrentText(config.alignment)
        self.controls.max_time_diff.setValue(config.max_time_diff)
        self.controls.gt_offset.setValue(config.gt_offset)
        self.controls.estimation_offset.setValue(config.estimation_offset)
        self.controls.image_offset.setValue(config.image_offset)
        self.controls.pcd_offset.setValue(config.pcd_offset)
        self.controls.preload_limit.setValue(config.preload_limit_mb)
        self.controls.decoded_cache_limit.setValue(config.decoded_cache_limit_mb)
        self.controls.pcd_cache_limit.setValue(config.pcd_cache_limit_mb)
        if config.custom_image_types:
            self.controls.custom_types_path.setText(config.custom_image_types)
        self.trajectory_panel.set_view(config.trajectory_view)
        self.trajectory_panel.set_display_frame(config.display_frame)
        self.trajectory_panel.set_follow(config.follow_enabled, config.follow_target)
        self.trajectory_panel.set_color("gt", config.gt_color)
        self.trajectory_panel.set_color("estimation", config.estimation_color)
        self.trajectory_panel.set_line_style("gt", config.gt_line_style)
        self.trajectory_panel.set_line_style("estimation", config.estimation_line_style)
        self.trajectory_panel.set_line_width("gt", config.gt_line_width)
        self.trajectory_panel.set_line_width("estimation", config.estimation_line_width)
        self.trajectory_panel.set_color("corner", config.corner_color)
        self.trajectory_panel.set_color("surf", config.surf_color)
        self.trajectory_panel.set_scene_settings(
            SceneSettings(
                background_color=config.scene_background_color,
                grid_color=config.scene_grid_color,
                grid_alpha=config.scene_grid_alpha,
                grid_spacing=config.scene_grid_spacing,
                grid_plane=config.scene_grid_plane,
                grid_offset=config.scene_grid_offset,
                legend_enabled=config.legend_enabled,
                legend_position=config.legend_position,
            )
        )
        quality_index = self.trajectory_panel.map_quality.findData(config.map_quality)
        self.trajectory_panel.map_quality.setCurrentIndex(max(0, quality_index))
        self._map_max_points = config.map_max_points
        self.trajectory_panel.map_point_size.setValue(config.map_point_size)
        self.trajectory_panel.show_corner.setChecked(config.show_corner)
        self.trajectory_panel.show_surf.setChecked(config.show_surf)
        self.trajectory_panel.show_lio_trajectory.setChecked(
            config.show_lio_trajectory
        )
        mode_index = self.timeline.playback_mode.findData(config.playback_mode)
        self.timeline.playback_mode.setCurrentIndex(max(0, mode_index))
        self.timeline.rate.setValue(config.playback_rate)
        self.timeline.fps_limit.setValue(round(config.playback_fps))
        policy_index = self.timeline.frame_policy.findData(config.frame_policy)
        self.timeline.frame_policy.setCurrentIndex(max(0, policy_index))
        scale_index = self.timeline.preview_scale.findData(config.preview_scale)
        self.timeline.preview_scale.setCurrentIndex(max(0, scale_index))
        self.timeline.loop.setChecked(config.loop)
        if config.gt:
            self._load_tum(config.gt, "gt")
        if config.estimation:
            self._load_tum(config.estimation, "estimation")
        if config.bag:
            self.controls.bag_path.setText(config.bag)
            self._pending_topic = config.image_topic
            self._pending_pcd_path = config.pcd_playback
            self._pending_pcd_as_est = config.pcd_as_est
            self._scan_bag()
        elif config.pcd_playback:
            self.controls.pcd_path.setText(config.pcd_playback)
            self._pending_pcd_as_est = config.pcd_as_est
            self._load_pcd_playback()

    def _save_session(self) -> None:
        if self._session_path is None:
            self._save_session_as()
            return
        try:
            save_session(self._session_path, self._current_session())
        except Exception as exc:
            QMessageBox.critical(self, "Unable to save session", str(exc))
            return
        self.statusBar().showMessage(f"Saved session: {self._session_path}")

    def _save_session_as(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Save session", "session.yaml", "YAML files (*.yaml *.yml)")
        if not path:
            return
        self._session_path = Path(path).resolve()
        self._save_session()

    def _load_initial_inputs(self) -> None:
        if self.args.session:
            self._open_session(self.args.session)
            return
        self.controls.sync_mode.setCurrentText(self.args.sync_mode)
        self.controls.alignment.setCurrentText(self.args.alignment)
        self.controls.max_time_diff.setValue(self.args.max_time_diff)
        self.controls.preload_limit.setValue(self.args.preload_limit_mb)
        self.controls.decoded_cache_limit.setValue(
            self.args.decoded_cache_limit_mb
        )
        self.controls.pcd_cache_limit.setValue(self.args.pcd_cache_limit_mb)
        self.controls.pcd_offset.setValue(self.args.pcd_offset)
        self._map_max_points = self.args.map_max_points
        quality_index = self.trajectory_panel.map_quality.findData(
            self.args.map_quality
        )
        self.trajectory_panel.map_quality.setCurrentIndex(max(0, quality_index))
        if self.args.custom_image_types:
            self.controls.custom_types_path.setText(self.args.custom_image_types)
        self.trajectory_panel.set_view(getattr(self.args, "trajectory_view", "xy"))
        mode_index = self.timeline.playback_mode.findData(self.args.playback_mode)
        self.timeline.playback_mode.setCurrentIndex(max(0, mode_index))
        self.timeline.rate.setValue(self.args.playback_rate)
        self.timeline.fps_limit.setValue(round(self.args.playback_fps))
        policy_index = self.timeline.frame_policy.findData(self.args.frame_policy)
        self.timeline.frame_policy.setCurrentIndex(max(0, policy_index))
        scale_index = self.timeline.preview_scale.findData(self.args.preview_scale)
        self.timeline.preview_scale.setCurrentIndex(max(0, scale_index))
        if self.args.gt:
            self._load_tum(self.args.gt, "gt")
        if self.args.est:
            self._load_tum(self.args.est, "estimation")
        if self.args.bag:
            self.controls.bag_path.setText(self.args.bag)
            self._pending_topic = self.args.image_topic
            self._pending_pcd_path = self.args.pcd_playback
            self._scan_bag()
        elif self.args.pcd_playback:
            self.controls.pcd_path.setText(self.args.pcd_playback)
            self._load_pcd_playback()

    def _show_about(self) -> None:
        QMessageBox.about(
            self,
            "About TUM Bag GUI",
            "TUM + ROS2 Bag Comparison V1\nTranslation-only trajectory evaluation synchronized to image frames.",
        )

    def closeEvent(self, event) -> None:
        self._closing = True
        self.view_manager.shutdown()
        if self._recording_run is not None:
            self._recording_run.cancelled = True
            self._recording_run.writer.cancel()
            self._recording_run.progress.close()
        self._map_generation += 1
        self._pcd_prefetch_generation += 1
        if self._bag_cancel_event is not None:
            self._bag_cancel_event.set()
        self._pause()
        self._invalidate_decode_pipeline(clear_cache=False)
        self.thread_pool.waitForDone(3000)
        super().closeEvent(event)
