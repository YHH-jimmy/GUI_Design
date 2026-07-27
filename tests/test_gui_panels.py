import os
from pathlib import Path
import time
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pyqtgraph as pg
import pytest
from PySide6.QtCore import QRect, QSettings
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication, QFileDialog

from tum_bag_gui.gui.control_panel import ControlPanel
from tum_bag_gui.gui.dataset_dialog import DatasetManagerDialog
from tum_bag_gui.gui.image_panel import ImagePanel
from tum_bag_gui.gui.input_setup_dialog import InputSetupDialog
from tum_bag_gui.gui.input_summary_bar import InputSummaryBar
from tum_bag_gui.gui.main_window import MainWindow
from tum_bag_gui.gui.recording_dialog import RecordingDialog
from tum_bag_gui.gui.timeline_panel import TimelinePanel
from tum_bag_gui.gui.trajectory_panel import TrajectoryPanel
from tum_bag_gui.gui.splash import create_startup_splash, set_startup_progress
from tum_bag_gui.gui.scene_settings_dialog import SceneSettings
from tum_bag_gui.bag.frame_index import DecodedFrameCache
from tum_bag_gui.bag.custom_types import ImageTypeRegistry
from tum_bag_gui.bag.topic_scanner import BagTopicPreview
from tum_bag_gui.core.dataset_registry import DatasetRegistry
from tum_bag_gui.core.recording import (
    MemoryProbeResult,
    MemorySnapshot,
    estimate_recording_memory,
)


def app():
    return QApplication.instance() or QApplication([])


def test_streaming_mode_disables_random_seek_controls():
    application = app()
    panel = TimelinePanel()
    panel.set_frame_count(10, full_seek=False)
    assert panel.first_button.isEnabled()
    assert panel.next_button.isEnabled()
    assert not panel.previous_button.isEnabled()
    assert not panel.last_button.isEnabled()
    assert not panel.slider.isEnabled()
    assert panel.mode_label.text() == "Streaming / limited seek"



def test_timeline_displays_source_processing_and_display_fps():
    application = app()
    panel = TimelinePanel()
    panel.set_fps(29.97, 27.456, target_fps=59.94, display_hz=60.0)
    assert panel.source_fps_label.text() == "Source FPS: 30.0"
    assert panel.target_fps_label.text() == "Target FPS: 59.9"
    assert panel.processing_fps_label.text() == "Processing FPS: 27.5"
    assert panel.display_hz_label.text() == "Display Hz: 60.0"
    panel.set_fps(None, 0.0, target_is_max=True)
    assert panel.source_fps_label.text() == "Source FPS: N/A"
    assert panel.target_fps_label.text() == "Target FPS: Max"
    assert panel.processing_fps_label.text() == "Processing FPS: 0.0"
    assert panel.display_hz_label.text() == "Display Hz: N/A"


def test_timeline_supports_custom_speed_fps_max_and_preview():
    application = app()
    panel = TimelinePanel()
    panel.rate.setValue(12.5)
    assert panel.rate.value() == 12.5
    panel.playback_mode.setCurrentIndex(panel.playback_mode.findData("fps"))
    assert panel.fps_limit.isVisibleTo(panel)
    assert not panel.rate.isVisibleTo(panel)
    panel.playback_mode.setCurrentIndex(panel.playback_mode.findData("max"))
    assert not panel.rate.isVisibleTo(panel)
    assert not panel.fps_limit.isVisibleTo(panel)
    panel.preview_scale.setCurrentIndex(panel.preview_scale.findData("quarter"))
    assert panel.preview_scale_value() == "quarter"


def test_startup_splash_displays_thin_progress_bar():
    application = app()
    splash, progress = create_startup_splash(application)
    set_startup_progress(application, progress, 55)
    assert splash.pixmap().isNull() is False
    assert progress.parent() is splash
    assert progress.value() == 55
    assert progress.height() == 5
    splash.close()


def test_recording_dialog_requires_successful_memory_probe(tmp_path, monkeypatch):
    application = app()
    monkeypatch.setenv("TUM_BAG_GUI_RECORD_DIR", str(tmp_path / "record_video"))
    estimate = estimate_recording_memory(640, 480)
    snapshot = MemorySnapshot(8 * 1024**3, 128 * 1024**2)
    result = MemoryProbeResult(
        "safe",
        "Memory probe passed",
        estimate,
        snapshot,
        snapshot,
        True,
    )
    dialog = RecordingDialog(
        640,
        480,
        4,
        probe_function=lambda _estimate: result,
    )
    assert Path(dialog.output_path.text()).parent == tmp_path / "record_video"
    dialog.output_path.setText(str(tmp_path / "capture.mp4"))
    assert not dialog.start_button.isEnabled()
    dialog._start_memory_check()
    deadline = time.monotonic() + 2.0
    while not dialog.start_button.isEnabled() and time.monotonic() < deadline:
        application.processEvents()
    assert dialog.start_button.isEnabled()
    dialog.quality.setCurrentIndex(dialog.quality.findData("compact"))
    dialog.camera_mode.setCurrentIndex(
        dialog.camera_mode.findData("follow-estimation")
    )
    settings = dialog.settings()
    assert settings.output_path == (tmp_path / "capture.mp4").resolve()
    assert settings.quality == "compact"
    assert settings.camera_mode == "follow-estimation"
    dialog.set_frame_size(1280, 720)
    assert not dialog.start_button.isEnabled()
    assert dialog.resolution_label.text().startswith("1280 x 720")
    assert "run Check Memory again" in dialog.memory_result.text()
    dialog.reject()


def test_trajectory_items_are_updated_in_place():
    application = app()
    panel = TrajectoryPanel()
    assert panel.color_value("gt") == "#005500"
    assert panel.color_value("estimation") == "#55007f"
    assert panel.color_value("corner") == "#ffaa00"
    assert panel.color_value("surf") == "#aa0000"
    panel.set_view("third")
    snapshot = panel.camera_snapshot()
    state = panel.begin_recording_lock()
    assert not panel.follow_enabled()
    assert not panel.auto_range.isChecked()
    assert not panel.view_selector.isEnabled()
    assert not panel.use_as_est_button.isEnabled()
    panel.end_recording_lock(state)
    assert panel.camera_snapshot() == snapshot
    assert not panel.use_as_est_button.isEnabled()
    panel.set_view("xy")
    full_item = panel.full_gt_item
    points = np.array([[0.0, 0.0, 0.0], [1.0, 2.0, 0.0]])
    panel.set_full_trajectories(points, points + 1.0)
    panel.set_frame(points[:1], points[:1] + 1.0, points[0], points[0] + 1.0)
    assert panel.full_gt_item is full_item
    x_data, y_data = panel.full_gt_item.getData()
    np.testing.assert_allclose(x_data, [0.0, 1.0])
    np.testing.assert_allclose(y_data, [0.0, 2.0])


def test_opengl_refresh_reuses_existing_map_chunks():
    application = app()
    panel = TrajectoryPanel()
    points = np.array([[0.0, 0.0, 0.0], [1.0, 2.0, 3.0]])
    panel.set_view("xyz")
    panel.set_map_snapshot(points, points, points)
    corner_item = panel._corner_chunks[0]
    panel.refresh_opengl_context()
    assert panel._corner_chunks[0] is corner_item
    np.testing.assert_allclose(corner_item.pos, points)


def test_trajectory_panel_saves_current_3d_view_as_png(
    tmp_path,
    monkeypatch,
):
    application = app()
    panel = TrajectoryPanel()
    image = QImage(64, 48, QImage.Format.Format_RGBA8888)
    image.fill(QColor("#123456"))
    monkeypatch.setattr(
        panel,
        "capture_3d_image",
        lambda width, height: image,
    )
    saved = []
    panel.screenshotSaved.connect(saved.append)
    output = panel.save_3d_screenshot(tmp_path / "point_cloud")
    assert output == (tmp_path / "point_cloud.png").resolve()
    assert output.is_file()
    loaded = QImage(str(output))
    assert (loaded.width(), loaded.height()) == (64, 48)
    assert saved == [str(output)]


def test_trajectory_projection_views_map_expected_axes():
    application = app()
    panel = TrajectoryPanel()
    points = np.array([[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]])
    panel.set_full_trajectories(points, points + 1.0)

    expected = {
        "xy": ([1.0, 4.0], [2.0, 5.0], "X", "Y"),
        "xz": ([1.0, 4.0], [3.0, 6.0], "X", "Z"),
        "yz": ([2.0, 5.0], [3.0, 6.0], "Y", "Z"),
    }
    for view, (horizontal, vertical, horizontal_label, vertical_label) in expected.items():
        panel.set_view(view)
        x_data, y_data = panel.full_gt_item.getData()
        np.testing.assert_allclose(x_data, horizontal)
        np.testing.assert_allclose(y_data, vertical)
        assert panel.plot.getAxis("bottom").labelText == horizontal_label
        assert panel.plot.getAxis("left").labelText == vertical_label


def test_xyz_view_updates_existing_3d_layers():
    application = app()
    panel = TrajectoryPanel()
    points = np.array([[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]])
    full_item = panel.full_gt_3d
    history_item = panel.gt_history_3d
    panel.set_view("xyz")
    panel.set_full_trajectories(points, points + 1.0)
    panel.set_frame(points, points + 1.0, points[-1], points[-1] + 1.0)

    assert panel.view_stack.currentWidget() is panel.gl_plot
    assert panel.full_gt_3d is full_item
    assert panel.gt_history_3d is history_item
    np.testing.assert_allclose(panel.full_gt_3d.pos, points)
    np.testing.assert_allclose(panel.gt_history_3d.pos, points)
    np.testing.assert_allclose(panel.error_3d.pos, [points[-1], points[-1] + 1.0])


def test_display_frame_converts_all_xyz_layers_from_ned_to_enu():
    application = app()
    panel = TrajectoryPanel()
    points = np.array([[1.0, 2.0, 3.0], [4.0, 5.0, -6.0]])
    expected = np.array([[2.0, 1.0, -3.0], [5.0, 4.0, 6.0]])

    panel.set_view("xyz")
    panel.set_full_trajectories(points, points + 1.0)
    panel.set_frame(points, points + 1.0, points[-1], points[-1] + 1.0)
    panel.set_map_snapshot(points, points + 1.0, points, keyframe_index=1)
    panel.set_display_frame("ned-to-enu")

    np.testing.assert_allclose(panel.full_gt_3d.pos, expected)
    np.testing.assert_allclose(panel.gt_history_3d.pos, expected)
    np.testing.assert_allclose(panel.lio_trajectory_3d.pos, expected)
    np.testing.assert_allclose(panel._corner_chunks[0].pos, expected)
    np.testing.assert_allclose(panel._map_corner, points)


def test_display_frame_applies_to_2d_projection():
    application = app()
    panel = TrajectoryPanel()
    points = np.array([[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]])
    panel.set_full_trajectories(points, None)
    panel.set_display_frame("ned-to-enu")
    panel.set_view("xz")

    x_data, z_data = panel.full_gt_item.getData()
    np.testing.assert_allclose(x_data, [2.0, 5.0])
    np.testing.assert_allclose(z_data, [-3.0, -6.0])


def test_top_third_and_follow_keep_target_in_display_frame():
    application = app()
    panel = TrajectoryPanel()
    point = np.array([1.0, 2.0, 3.0])
    panel.set_display_frame("ned-to-enu")
    panel.set_view("top")
    assert panel.view_stack.currentWidget() is panel.gl_plot
    panel.set_follow(True, "gt")
    panel.set_frame(np.empty((0, 3)), np.empty((0, 3)), point, None)
    center = panel.gl_plot.opts["center"]
    np.testing.assert_allclose([center.x(), center.y(), center.z()], [2.0, 1.0, -3.0])
    panel.set_view("third")
    assert panel.view_stack.currentWidget() is panel.gl_plot
    panel.set_view("xy")
    panel.set_frame(np.empty((0, 3)), np.empty((0, 3)), None, None)
    assert panel.follow_enabled()


def test_recording_follow_moves_camera_and_restores_previous_state():
    application = app()
    panel = TrajectoryPanel()
    panel.set_view("xyz")
    panel.set_follow(False, "estimation")
    first = np.array([1.0, 2.0, 3.0])
    second = np.array([4.0, 5.0, 6.0])
    panel.set_frame(first.reshape(1, 3), np.empty((0, 3)), first, None)
    state = panel.begin_recording_lock("follow-gt")
    assert panel.follow_enabled()
    assert panel.follow_target_value() == "gt"
    panel.set_frame(
        np.vstack((first, second)),
        np.empty((0, 3)),
        second,
        None,
    )
    center = panel.gl_plot.opts["center"]
    np.testing.assert_allclose(
        [center.x(), center.y(), center.z()],
        second,
    )
    panel.end_recording_lock(state)
    assert not panel.follow_enabled()
    assert panel.follow_target_value() == "estimation"


def test_top_and_third_accept_full_trajectory_refreshes():
    application = app()
    panel = TrajectoryPanel()
    points = np.array([[0.0, 0.0, 0.0], [1.0, 2.0, 3.0]])
    for view in ("top", "third"):
        panel.set_view(view)
        panel.set_full_trajectories(points, points)
        panel.set_frame(points, points, points[-1], points[-1])
        np.testing.assert_allclose(panel.full_gt_3d.pos, points)


def test_trajectory_and_pointcloud_appearance_updates_existing_items():
    application = app()
    panel = TrajectoryPanel()
    panel.set_color("gt", "#ff0000")
    panel.set_color("corner", "#00ff00")
    panel.set_line_style("gt", "dash")
    panel.set_line_width("gt", 5.0)
    panel.set_map_snapshot(np.array([[0.0, 0.0, 0.0]]), None, None)
    assert panel.color_value("gt") == "#ff0000"
    assert panel.line_style_value("gt") == "dash"
    assert panel.line_width_value("gt") == 5.0
    assert panel.full_gt_item.opts["pen"].widthF() == 5.0
    assert panel.gt_history_item.opts["pen"].widthF() == 7.0
    assert panel.full_gt_3d.width == 5.0
    assert panel.gt_history_3d.width == 7.0
    assert panel.full_gt_width_3d.size == 5.0
    assert panel.gt_history_width_3d.size == 7.0
    assert panel.gt_history_item.opts["pen"].style() == pg.QtCore.Qt.PenStyle.DashLine
    np.testing.assert_allclose(panel._corner_chunks[0].color[:3], [0.0, 1.0, 0.0])


def test_3d_scene_settings_update_grid_and_are_retained():
    application = app()
    panel = TrajectoryPanel()
    settings = SceneSettings(
        background_color="#101010",
        grid_color="#ff0000",
        grid_alpha=0.5,
        grid_spacing=2.0,
        grid_plane="xz",
        grid_offset=1.0,
        legend_enabled=False,
        legend_position="bottom-left",
    )
    panel.set_scene_settings(settings)
    assert panel.scene_settings() == settings
    color = panel.gl_grid.color()
    assert color.redF() == 1.0
    assert color.alphaF() == pytest.approx(0.5, abs=1e-4)
    assert panel.gl_grid.spacing() == [2, 2, 1]
    assert not panel.legend_overlay.isVisible()


def test_3d_legend_only_lists_visible_layers_with_data():
    application = app()
    panel = TrajectoryPanel()
    points = np.array([[0.0, 0.0, 0.0], [1.0, 2.0, 3.0]])
    panel.set_view("xyz")
    assert panel.legend_entries() == ()

    panel.set_full_trajectories(points, points + 1.0)
    panel.set_frame(points, points + 1.0, points[-1], points[-1] + 1.0)
    panel.set_map_snapshot(points, points, points)
    assert [entry.label for entry in panel.legend_entries()] == [
        "GT",
        "EST",
        "Corner",
        "Surf",
        "LIO",
        "Error",
    ]

    panel.show_corner.setChecked(False)
    assert "Corner" not in {
        entry.label for entry in panel.legend_entries()
    }
    panel.set_color("gt", "#123456")
    assert panel.legend_entries()[0].color == "#123456"
    panel.set_view("xy")
    assert panel.legend_entries() == ()


def test_3d_legend_settings_control_overlay_and_capture():
    application = app()
    panel = TrajectoryPanel()
    points = np.array([[0.0, 0.0, 0.0]])
    panel.set_view("xyz")
    panel.set_full_trajectories(points, None)
    panel.resize(320, 240)
    panel.show()
    application.processEvents()

    panel.set_legend(True, "top-left")
    assert panel.legend_overlay.isVisible()
    assert panel.scene_settings().legend_position == "top-left"
    image = QImage(320, 240, QImage.Format.Format_RGBA8888)
    image.fill(QColor("#ffffff"))
    panel._paint_legend_on_image(image)
    assert QColor(image.pixel(15, 15)) != QColor("#ffffff")

    panel.set_legend(False, "bottom-right")
    assert not panel.legend_overlay.isVisible()
    assert panel.legend_entries() == ()
    panel.close()


def test_recording_timestamp_overlay_avoids_legend():
    legend = QRect(12, 12, 120, 120)
    overlay = MainWindow._recording_overlay_rect(640, 480, legend)
    assert not overlay.intersects(legend)
    assert QRect(0, 0, 640, 480).contains(overlay)


def test_image_panel_accepts_bgr_frame():
    application = app()
    panel = ImagePanel()
    panel.resize(320, 240)
    panel.set_image(np.zeros((48, 64, 3), dtype=np.uint8))
    assert panel._source_image is not None
    assert panel._source_image.width() == 64
    assert panel._source_image.height() == 48
    assert panel._source_image.format() == panel._source_image.Format.Format_BGR888


def test_bag_progress_displays_frames_percent_and_payload_size():
    application = app()
    panel = ControlPanel()
    panel.begin_bag_progress()
    assert not panel.bag_progress.isHidden()
    assert not panel.scan_button.isEnabled()
    assert not panel.load_topic_button.isEnabled()
    assert not panel.sync_mode.isEnabled()
    assert not panel.bag_browse_button.isEnabled()
    assert panel.cancel_bag_button.isEnabled()

    panel.update_bag_progress(25, 100, 10 * 1024 * 1024)
    assert panel.bag_progress.maximum() == 100
    assert panel.bag_progress.value() == 25
    assert "25 / 100 (25.0%)" in panel.bag_progress.format()
    assert "10.0 MB" in panel.bag_progress.format()

    panel.finish_bag_progress(100, 40 * 1024 * 1024)
    assert panel.scan_button.isEnabled()
    assert panel.load_topic_button.isEnabled()
    assert panel.sync_mode.isEnabled()
    assert "100 frames" in panel.bag_progress.format()


def test_control_panel_exposes_custom_type_tsv_path():
    application = app()
    panel = ControlPanel()
    panel.custom_types_path.setText("camera_types.tsv")
    assert panel.custom_types_path.text() == "camera_types.tsv"


def test_input_setup_cancel_restores_staged_values():
    application = app()
    panel = ControlPanel()
    panel.gt_path.setText("original.tum")
    panel.sync_mode.setCurrentText("auto")
    dialog = InputSetupDialog(panel)
    settings_events = []
    panel.settingsChanged.connect(lambda: settings_events.append("changed"))

    dialog.open_for_editing()
    panel.gt_path.setText("draft.tum")
    panel.sync_mode.setCurrentText("relative")
    assert panel.changes_deferred
    assert settings_events == []

    dialog.reject()
    assert panel.gt_path.text() == "original.tum"
    assert panel.sync_mode.currentText() == "auto"
    assert not panel.changes_deferred


def test_input_setup_apply_emits_once_and_keeps_staged_values():
    application = app()
    panel = ControlPanel()
    dialog = InputSetupDialog(panel)
    applied = []
    dialog.applyRequested.connect(lambda: applied.append(True))

    dialog.open_for_editing()
    panel.gt_path.setText("gt.tum")
    dialog.apply_button.click()

    assert applied == [True]
    assert panel.gt_path.text() == "gt.tum"
    assert not panel.changes_deferred


def test_input_setup_force_reload_emits_separate_signal():
    application = app()
    panel = ControlPanel()
    dialog = InputSetupDialog(panel)
    requested = []
    dialog.forceReloadRequested.connect(lambda: requested.append(True))

    dialog.open_for_editing()
    dialog.force_reload_button.click()

    assert requested == [True]
    assert not panel.changes_deferred


def test_input_setup_requires_scan_and_supported_topic_for_bag():
    application = app()
    panel = ControlPanel()
    dialog = InputSetupDialog(panel)
    panel.bag_path.setText("/dataset/bag")
    dialog.open_for_editing()
    assert not dialog.apply_button.isEnabled()
    assert not dialog.force_reload_button.isEnabled()
    adapter = ImageTypeRegistry().get("sensor_msgs/msg/Image")
    previews = [
        BagTopicPreview("/odom", "nav_msgs/msg/Odometry", 4),
        BagTopicPreview("/image", "sensor_msgs/msg/Image", 9, adapter),
    ]
    panel.set_topics([type("Topic", (), {"name": "/image", "message_type": "sensor_msgs/msg/Image", "adapter": adapter})()])
    dialog.set_topic_preview("/dataset/bag", "", previews)
    dialog.topic_preview.selectRow(0)
    assert not dialog.apply_button.isEnabled()
    dialog.topic_preview.selectRow(1)
    assert dialog.apply_button.isEnabled()
    assert dialog.force_reload_button.isEnabled()
    dialog.reject()


def test_input_summary_mirrors_loading_progress():
    application = app()
    panel = ControlPanel()
    summary = InputSummaryBar()
    panel.progressChanged.connect(summary.set_progress)

    panel.begin_bag_progress()
    panel.update_bag_progress(25, 100, 10 * 1024 * 1024)
    assert summary.progress.isVisibleTo(summary)
    assert summary.progress.value() == 25
    assert "25 / 100" in summary.progress.format()
    assert summary.cancel_button.isVisibleTo(summary)


def test_control_panel_lists_and_locks_dataset_roots(tmp_path):
    application = app()
    registry = DatasetRegistry(tmp_path / "datasets.yaml")
    first = registry.add(tmp_path / "first", "First")
    second = registry.add(tmp_path / "second", "Second")
    registry.set_default(second.path)
    panel = ControlPanel()
    panel.set_datasets(registry.ordered_entries(), second.path)
    assert panel.current_dataset_path() == second.path
    assert "Second" in panel.dataset.currentText()
    panel.set_bag_loading(True)
    assert not panel.dataset.isEnabled()
    assert not panel.dataset_add_button.isEnabled()
    assert not panel.dataset_manage_button.isEnabled()
    panel.set_bag_loading(False)
    assert panel.dataset.isEnabled()
    assert panel.dataset_add_button.isEnabled()


def test_dataset_manager_dialog_displays_missing_paths(tmp_path):
    application = app()
    registry = DatasetRegistry(tmp_path / "datasets.yaml")
    registry.add(tmp_path / "missing", "Missing dataset")
    dialog = DatasetManagerDialog(registry)
    assert dialog.table.rowCount() == 1
    assert "[Missing]" in dialog.table.item(0, 1).text()
    dialog.close()


def main_window_args():
    return SimpleNamespace(
        session=None,
        sync_mode="auto",
        alignment="none",
        max_time_diff=0.05,
        preload_limit_mb=512,
        decoded_cache_limit_mb=512,
        pcd_cache_limit_mb=256,
        custom_image_types=None,
        trajectory_view="xy",
        playback_mode="speed",
        playback_rate=1.0,
        playback_fps=60.0,
        frame_policy="realtime-skip",
        preview_scale="full",
        gt=None,
        est=None,
        bag=None,
        image_topic=None,
        pcd_playback=None,
        pcd_offset=0.0,
        map_quality="auto",
        map_max_points=2_000_000,
    )


def test_main_window_locks_all_actions_during_bag_loading():
    application = app()
    window = MainWindow(main_window_args())
    window._set_bag_busy(True)
    assert not window.controls.bag_path.isEnabled()
    assert not window.controls.sync_mode.isEnabled()
    assert not window.timeline.isEnabled()
    assert not window.trajectory_panel.isEnabled()
    assert not window.open_session_action.isEnabled()
    assert not window.detach_trajectory_action.isEnabled()
    assert not window.about_action.isEnabled()
    assert window.exit_action.isEnabled()
    window._set_bag_busy(False)
    assert window.controls.bag_path.isEnabled()
    assert window.timeline.isEnabled()
    assert window.open_session_action.isEnabled()
    window.close()


def test_main_window_persists_detached_trajectory_view(tmp_path):
    application = app()
    settings = QSettings(
        str(tmp_path / "window.ini"),
        QSettings.Format.IniFormat,
    )
    window = MainWindow(main_window_args(), window_settings=settings)
    window.show()
    application.processEvents()
    window.detach_trajectory_action.setChecked(True)
    application.processEvents()
    assert window.view_manager.is_detached("trajectory")
    viewer = window.view_manager.window("trajectory")
    assert viewer.parent() is None
    assert not viewer.isModal()
    assert viewer.centralWidget() is window.trajectory_panel
    assert window.isEnabled()
    window.view_manager.save_all_states()
    assert settings.value(
        "workspace/views/trajectory/detached",
        type=bool,
    )
    window.close()
    restored = MainWindow(main_window_args(), window_settings=settings)
    restored.show()
    application.processEvents()
    assert restored.view_manager.is_detached("trajectory")
    assert restored.detach_trajectory_action.isChecked()
    restored.view_manager.set_detached("trajectory", False)
    assert restored.trajectory_host.view() is restored.trajectory_panel
    restored.close()


def test_main_window_migrates_legacy_trajectory_dock_state(tmp_path):
    application = app()
    settings = QSettings(
        str(tmp_path / "window.ini"),
        QSettings.Format.IniFormat,
    )
    settings.setValue("trajectory_dock/floating", True)
    window = MainWindow(main_window_args(), window_settings=settings)
    window.show()
    application.processEvents()
    assert window.view_manager.is_detached("trajectory")
    assert settings.value(
        "workspace/views/trajectory/detached",
        type=bool,
    )
    window.close()


def test_main_window_uses_compact_input_summary_instead_of_inline_controls():
    application = app()
    window = MainWindow(main_window_args())
    central_layout = window.centralWidget().layout()

    assert central_layout.itemAt(0).widget() is window.input_summary
    assert window.controls.parentWidget() is window.input_setup_dialog
    assert window.input_summary.summary.text().startswith("Dataset:")
    window.close()


def test_apply_and_load_uses_preselected_topic_and_queues_pcd(monkeypatch):
    application = app()
    window = MainWindow(main_window_args())
    calls = []
    monkeypatch.setattr(
        window,
        "_load_selected_topic",
        lambda: calls.append("load"),
    )
    window.controls.bag_path.setText("/dataset/bag")
    window.controls.pcd_path.setText("/results/playback")

    window._apply_input_setup()

    assert calls == ["load"]
    assert window._pending_pcd_path == "/results/playback"
    window.close()


def test_force_reload_reloads_same_bag_and_pcd(monkeypatch):
    application = app()
    window = MainWindow(main_window_args())
    calls = []
    monkeypatch.setattr(window, "_load_selected_topic", lambda: calls.append("bag"))
    monkeypatch.setattr(window, "_settings_changed", lambda: None)
    window.controls.bag_path.setText("/dataset/bag")
    window.controls.pcd_path.setText("/results/playback")
    window.frame_source = SimpleNamespace(bag_path="/dataset/bag", topic=SimpleNamespace(name="/image"))
    window.pcd_source = SimpleNamespace(metadata=SimpleNamespace(root=__import__("pathlib").Path("/results/playback")))

    window._apply_input_setup(force_reload=True)

    assert calls == ["bag"]
    assert window._pending_pcd_path == "/results/playback"
    window.close()


def test_force_reload_releases_old_caches_before_starting(monkeypatch):
    application = app()
    window = MainWindow(main_window_args())
    calls = []

    class Cache:
        def clear(self):
            calls.append("clear")

    window.frame_source = SimpleNamespace(serialized_cache=Cache())
    window.decoded_cache = Cache()
    window.pcd_cache = Cache()
    monkeypatch.setattr(window, "_apply_input_setup", lambda force_reload=False: calls.append(force_reload))

    window._force_reload_inputs()

    assert calls.count("clear") == 3
    assert calls[-1] is True
    assert window.frame_source is None
    assert window.pcd_cache is None
    window.close()


def test_main_window_selects_default_dataset_and_clears_gt_bag_only(tmp_path):
    application = app()
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    registry = DatasetRegistry(tmp_path / "datasets.yaml")
    registry.add(first, "First")
    registry.add(second, "Second")
    registry.set_default(first)
    registry.save()

    window = MainWindow(main_window_args(), dataset_registry=registry)
    assert window.controls.current_dataset_path() == str(first.resolve())
    window.controls.gt_path.setText(str(first / "gt.tum"))
    window.controls.est_path.setText("/results/estimate.tum")
    window.controls.bag_path.setText(str(first / "bag"))

    window._dataset_changed(str(second.resolve()))
    assert window.controls.current_dataset_path() == str(second.resolve())
    assert window.controls.gt_path.text() == ""
    assert window.controls.bag_path.text() == ""
    assert window.controls.est_path.text() == "/results/estimate.tum"
    window.close()


def test_gt_and_bag_browsers_start_from_selected_dataset(
    tmp_path,
    monkeypatch,
):
    application = app()
    dataset_root = tmp_path / "dataset"
    dataset_root.mkdir()
    registry = DatasetRegistry(tmp_path / "datasets.yaml")
    registry.add(dataset_root, "Dataset")
    registry.save()
    window = MainWindow(main_window_args(), dataset_registry=registry)
    initial_directories = []

    def fake_open_file(parent, title, directory, file_filter):
        initial_directories.append(("gt", directory))
        return "", ""

    def fake_open_directory(parent, title, directory):
        initial_directories.append(("bag", directory))
        return ""

    monkeypatch.setattr(QFileDialog, "getOpenFileName", fake_open_file)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", fake_open_directory)
    window._browse_tum("gt")
    window._browse_bag()

    expected = str(dataset_root.resolve())
    assert initial_directories == [("gt", expected), ("bag", expected)]
    window.close()


def test_decode_queue_is_bounded_and_prioritizes_current_frame(monkeypatch):
    application = app()
    window = MainWindow(main_window_args())

    class FakeSource:
        full_seek_available = True
        records = [SimpleNamespace() for _ in range(20)]

        def __len__(self):
            return len(self.records)

    window.frame_source = FakeSource()
    window.decoded_cache = DecodedFrameCache(max_bytes=1024)
    monkeypatch.setattr(window, "_pump_decode_queue", lambda: None)
    for index in range(10):
        window._queue_decode(index, priority=1)
    assert len(window._decode_pending) == 6
    assert len(window._decode_queue) == 6

    window._queue_decode(10, priority=0)
    assert len(window._decode_pending) == 6
    assert 10 in window._decode_pending
    assert window._decode_queue[0] == (0, 10)
    window.close()
