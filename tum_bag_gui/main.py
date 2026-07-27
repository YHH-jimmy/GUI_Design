import argparse
import os
import sys
from pathlib import Path

from .utils.logging_utils import configure_logging
from .utils.runtime_checks import missing_gui_modules


def build_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Synchronize TUM trajectories with an image topic in a ROS2 bag."
    )
    parser.add_argument("--gt", help="Ground-truth TUM file")
    parser.add_argument("--est", help="Estimation TUM file")
    parser.add_argument("--bag", help="ROS2 sqlite3 bag directory")
    parser.add_argument("--image-topic", help="Image or CompressedImage topic")
    parser.add_argument(
        "--custom-image-types",
        help="TSV file mapping custom ROS2 message types to image fields",
    )
    parser.add_argument("--sync-mode", choices=("auto", "absolute", "relative"), default="auto")
    parser.add_argument("--alignment", choices=("none", "origin", "se3"), default="none")
    parser.add_argument("--trajectory-view", choices=("xy", "xz", "yz", "xyz", "top", "third"), default="xy")
    parser.add_argument("--max-time-diff", type=float, default=0.05)
    parser.add_argument(
        "--playback-mode",
        choices=("speed", "fps", "max"),
        default="speed",
    )
    parser.add_argument("--playback-rate", type=float, default=1.0)
    parser.add_argument("--playback-fps", type=float, default=60.0)
    parser.add_argument(
        "--frame-policy",
        choices=("realtime-skip", "every-frame"),
        default="realtime-skip",
    )
    parser.add_argument(
        "--preview-scale",
        choices=("full", "half", "quarter"),
        default="full",
    )
    parser.add_argument("--preload-limit-mb", type=int, default=512)
    parser.add_argument("--decoded-cache-limit-mb", type=int, default=512)
    parser.add_argument("--pcd-playback", help="LIO-SAM playback directory or its parent")
    parser.add_argument("--pcd-offset", type=float, default=0.0)
    parser.add_argument("--pcd-cache-limit-mb", type=int, default=256)
    parser.add_argument(
        "--map-quality",
        choices=("auto", "full", "voxel-0.1", "voxel-0.2", "voxel-0.5"),
        default="auto",
    )
    parser.add_argument("--map-max-points", type=int, default=2_000_000)
    parser.add_argument("--session", help="YAML session file")
    parser.add_argument("--debug", action="store_true")
    profile_group = parser.add_mutually_exclusive_group()
    profile_group.add_argument(
        "--profile",
        action="store_true",
        help="Enable detailed performance profiling",
    )
    profile_group.add_argument(
        "--profile-level",
        choices=("basic", "detailed"),
        help="Enable performance profiling at the selected level",
    )
    return parser


def resolve_profile_level(args: argparse.Namespace) -> str | None:
    if args.profile:
        return "detailed"
    return args.profile_level


def main(argv: list[str] | None = None) -> int:
    args = build_argument_parser().parse_args(argv)
    if args.max_time_diff < 0:
        raise SystemExit("--max-time-diff must be non-negative")
    if args.playback_rate <= 0:
        raise SystemExit("--playback-rate must be positive")
    if args.playback_fps <= 0:
        raise SystemExit("--playback-fps must be positive")
    if args.preload_limit_mb <= 0:
        raise SystemExit("--preload-limit-mb must be positive")
    if args.decoded_cache_limit_mb <= 0:
        raise SystemExit("--decoded-cache-limit-mb must be positive")
    if args.pcd_cache_limit_mb <= 0:
        raise SystemExit("--pcd-cache-limit-mb must be positive")
    if args.map_max_points <= 0:
        raise SystemExit("--map-max-points must be positive")
    configure_logging(args.debug)
    profile_level = resolve_profile_level(args)
    profiler = None
    if profile_level is not None:
        from .profiling import PerformanceProfiler

        output_dir = Path(
            os.environ.get("TUM_BAG_GUI_PROFILE_DIR", str(Path.cwd() / "logs" / "performance"))
        )
        try:
            profiler = PerformanceProfiler(profile_level, output_dir)
        except (OSError, ValueError) as exc:
            raise SystemExit(f"Unable to start performance profiler: {exc}") from exc

    try:
        from PySide6.QtCore import QElapsedTimer, Qt, QTimer
        from PySide6.QtWidgets import QApplication, QMessageBox
    except ImportError as exc:
        raise SystemExit(
            "PySide6 is not installed. Run ./install_dependencies.sh, then retry."
        ) from exc
    # Floating the trajectory dock may recreate the native window and its
    # QOpenGLWidget context. Sharing keeps pyqtgraph shaders and textures valid.
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    app = QApplication(sys.argv[:1])
    app.setApplicationName("TUM Bag GUI")
    from .gui.splash import (
        create_startup_splash,
        remaining_splash_duration_ms,
        set_startup_progress,
    )

    splash_timer = QElapsedTimer()
    splash_timer.start()
    splash, splash_progress = create_startup_splash(app)
    set_startup_progress(app, splash_progress, 20)
    try:
        # Keep the cover visible while doing the same dependency checks that the
        # launcher traditionally performed before opening the GUI.
        missing = missing_gui_modules(
            lambda index, total: set_startup_progress(
                app,
                splash_progress,
                20 + int(45 * index / total),
            )
        )
        if missing:
            module_list = ", ".join(missing)
            raise RuntimeError(
                f"Missing Python module(s): {module_list}. "
                "Run ./install_dependencies.sh, then retry."
            )

        # MainWindow imports OpenGL and ROS-backed widgets after the splash is visible.
        from .gui.main_window import MainWindow

        set_startup_progress(app, splash_progress, 70)
        window = MainWindow(args, profiler=profiler)
    except Exception as exc:
        splash.close()
        QMessageBox.critical(
            None,
            "TUM Bag GUI could not start",
            f"{exc}\n\nRun ./run_tum_bag_gui.sh --check for a complete environment report.",
        )
        if profiler is not None:
            profiler.finalize()
        return 1
    window.resize(1440, 900)
    set_startup_progress(app, splash_progress, 90)

    def show_main_window() -> None:
        splash_progress.setValue(100)
        window.show()
        splash.finish(window)

    QTimer.singleShot(remaining_splash_duration_ms(splash_timer.elapsed()), show_main_window)
    try:
        return app.exec()
    finally:
        if profiler is not None:
            profiler.finalize()


if __name__ == "__main__":
    raise SystemExit(main())
