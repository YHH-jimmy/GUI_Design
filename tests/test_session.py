import pytest

from tum_bag_gui.core.session import SessionConfig, load_session, save_session


def test_session_round_trip(tmp_path):
    path = tmp_path / "session.yaml"
    original = SessionConfig(
        gt="gt.tum",
        image_topic="/image",
        custom_image_types="types.tsv",
        pcd_playback="playback",
        image_offset=0.2,
        pcd_offset=-0.1,
        alignment="se3",
        trajectory_view="xyz",
        display_frame="ned-to-enu",
        follow_enabled=True,
        follow_target="gt",
        gt_line_width=4.0,
        estimation_line_width=2.5,
        scene_background_color="#111111",
        scene_grid_color="#eeeeee",
        scene_grid_alpha=0.5,
        scene_grid_spacing=2.0,
        scene_grid_plane="xz",
        scene_grid_offset=1.5,
        legend_enabled=False,
        legend_position="bottom-left",
        playback_mode="fps",
        playback_rate=7.5,
        playback_fps=120.0,
        frame_policy="every-frame",
        preview_scale="quarter",
        preload_limit_mb=64,
        decoded_cache_limit_mb=256,
        pcd_cache_limit_mb=128,
        map_quality="voxel-0.2",
        map_max_points=500_000,
        map_point_size=3.0,
        show_surf=False,
    )
    save_session(path, original)
    loaded = load_session(path)
    assert loaded == original


def test_old_session_uses_new_playback_defaults(tmp_path):
    path = tmp_path / "old.yaml"
    path.write_text(
        "version: 1\nplayback:\n  rate: 2.0\n  loop: true\nbag:\n  preload_limit_mb: 32\n",
        encoding="utf-8",
    )
    loaded = load_session(path)
    assert loaded.playback_mode == "speed"
    assert loaded.playback_fps == 60.0
    assert loaded.frame_policy == "realtime-skip"
    assert loaded.preview_scale == "full"
    assert loaded.decoded_cache_limit_mb == 512
    assert loaded.pcd_cache_limit_mb == 256
    assert loaded.map_quality == "auto"
    assert loaded.map_max_points == 2_000_000
    assert loaded.display_frame == "native"
    assert not loaded.follow_enabled
    assert loaded.follow_target == "estimation"
    assert loaded.gt_line_width == 1.0
    assert loaded.estimation_line_width == 1.0
    assert loaded.gt_color == "#005500"
    assert loaded.estimation_color == "#55007f"
    assert loaded.corner_color == "#ffaa00"
    assert loaded.surf_color == "#aa0000"
    assert loaded.legend_enabled
    assert loaded.legend_position == "top-right"


def test_invalid_session_version(tmp_path):
    path = tmp_path / "session.yaml"
    path.write_text("version: 2\n", encoding="utf-8")
    with pytest.raises(ValueError, match="version: 1"):
        load_session(path)
