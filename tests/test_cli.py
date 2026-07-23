import pytest

from tum_bag_gui.main import build_argument_parser, resolve_profile_level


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
