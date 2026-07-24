import pytest

from tum_bag_gui.main import build_argument_parser, resolve_profile_level
from tum_bag_gui.gui.splash import cover_asset_path, remaining_splash_duration_ms
from tum_bag_gui.utils.runtime_checks import REQUIRED_GUI_MODULES


def test_cli_accepts_evo_style_se3_alignment():
    args = build_argument_parser().parse_args(
        [
            "--alignment",
            "se3",
            "--trajectory-view",
            "xyz",
            "--custom-image-types",
            "types.tsv",
        ]
    )
    assert args.alignment == "se3"
    assert args.trajectory_view == "xyz"
    assert args.custom_image_types == "types.tsv"


def test_cli_accepts_top_and_third_trajectory_views():
    parser = build_argument_parser()
    assert parser.parse_args(["--trajectory-view", "top"]).trajectory_view == "top"
    assert parser.parse_args(["--trajectory-view", "third"]).trajectory_view == "third"


def test_profile_shorthand_resolves_to_detailed():
    parser = build_argument_parser()
    assert resolve_profile_level(parser.parse_args([])) is None
    assert resolve_profile_level(parser.parse_args(["--profile"])) == "detailed"
    assert resolve_profile_level(parser.parse_args(["--profile-level", "basic"])) == "basic"
    assert (
        resolve_profile_level(parser.parse_args(["--profile-level", "detailed"]))
        == "detailed"
    )


def test_profile_options_are_mutually_exclusive():
    with pytest.raises(SystemExit):
        build_argument_parser().parse_args(["--profile", "--profile-level", "basic"])


def test_cli_accepts_image_performance_controls():
    args = build_argument_parser().parse_args(
        [
            "--playback-mode",
            "fps",
            "--playback-fps",
            "120",
            "--playback-rate",
            "12.5",
            "--frame-policy",
            "every-frame",
            "--preview-scale",
            "quarter",
            "--decoded-cache-limit-mb",
            "768",
        ]
    )
    assert args.playback_mode == "fps"
    assert args.playback_fps == 120
    assert args.playback_rate == 12.5
    assert args.frame_policy == "every-frame"
    assert args.preview_scale == "quarter"
    assert args.decoded_cache_limit_mb == 768


def test_cli_accepts_pcd_playback_controls():
    args = build_argument_parser().parse_args(
        [
            "--pcd-playback",
            "run/playback",
            "--pcd-offset",
            "-0.25",
            "--pcd-cache-limit-mb",
            "128",
            "--map-quality",
            "voxel-0.2",
            "--map-max-points",
            "750000",
        ]
    )
    assert args.pcd_playback == "run/playback"
    assert args.pcd_offset == -0.25
    assert args.pcd_cache_limit_mb == 128
    assert args.map_quality == "voxel-0.2"
    assert args.map_max_points == 750000


def test_splash_asset_and_minimum_duration_are_available():
    assert cover_asset_path().is_file()
    assert remaining_splash_duration_ms(0) == 1000
    assert remaining_splash_duration_ms(250) == 750
    assert remaining_splash_duration_ms(1200) == 0


def test_runtime_checks_cover_the_launcher_gui_dependencies():
    assert REQUIRED_GUI_MODULES == (
        "pyqtgraph",
        "OpenGL",
        "numpy",
        "cv2",
        "rclpy",
        "rosbag2_py",
        "cv_bridge",
    )
