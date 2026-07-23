import pytest

from tum_bag_gui.core.session import SessionConfig, load_session, save_session


def test_session_round_trip(tmp_path):
    path = tmp_path / "session.yaml"
    original = SessionConfig(
        gt="gt.tum",
        image_topic="/image",
        custom_image_types="types.tsv",
        image_offset=0.2,
        alignment="se3",
        trajectory_view="xyz",
        playback_mode="fps",
        playback_rate=7.5,
        playback_fps=120.0,
        frame_policy="every-frame",
        preview_scale="quarter",
        preload_limit_mb=64,
        decoded_cache_limit_mb=256,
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


def test_invalid_session_version(tmp_path):
    path = tmp_path / "session.yaml"
    path.write_text("version: 2\n", encoding="utf-8")
    with pytest.raises(ValueError, match="version: 1"):
        load_session(path)
