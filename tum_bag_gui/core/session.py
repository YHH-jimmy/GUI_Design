from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import yaml


@dataclass
class SessionConfig:
    gt: str | None = None
    estimation: str | None = None
    bag: str | None = None
    image_topic: str | None = None
    custom_image_types: str | None = None
    sync_mode: str = "auto"
    max_time_diff: float = 0.05
    gt_offset: float = 0.0
    estimation_offset: float = 0.0
    image_offset: float = 0.0
    alignment: str = "none"
    trajectory_view: str = "xy"
    playback_mode: str = "speed"
    playback_rate: float = 1.0
    playback_fps: float = 60.0
    frame_policy: str = "realtime-skip"
    preview_scale: str = "full"
    loop: bool = False
    preload_limit_mb: int = 512
    decoded_cache_limit_mb: int = 512

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": 1,
            "files": {
                "gt": self.gt,
                "estimation": self.estimation,
                "bag": self.bag,
                "image_topic": self.image_topic,
                "custom_image_types": self.custom_image_types,
            },
            "synchronization": {
                "mode": self.sync_mode,
                "max_time_diff": self.max_time_diff,
                "gt_offset": self.gt_offset,
                "estimation_offset": self.estimation_offset,
                "image_offset": self.image_offset,
            },
            "trajectory": {"alignment": self.alignment, "view": self.trajectory_view},
            "playback": {
                "mode": self.playback_mode,
                "rate": self.playback_rate,
                "fps_limit": self.playback_fps,
                "frame_policy": self.frame_policy,
                "loop": self.loop,
            },
            "image": {"preview_scale": self.preview_scale},
            "bag": {
                "preload_limit_mb": self.preload_limit_mb,
                "decoded_cache_limit_mb": self.decoded_cache_limit_mb,
            },
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "SessionConfig":
        if not isinstance(data, dict) or data.get("version") != 1:
            raise ValueError("Session must be a mapping with version: 1")
        files = data.get("files") or {}
        sync = data.get("synchronization") or {}
        trajectory = data.get("trajectory") or {}
        playback = data.get("playback") or {}
        image = data.get("image") or {}
        bag_settings = data.get("bag") or {}
        config = cls(
            gt=files.get("gt"),
            estimation=files.get("estimation"),
            bag=files.get("bag"),
            image_topic=files.get("image_topic"),
            custom_image_types=files.get("custom_image_types"),
            sync_mode=str(sync.get("mode", "auto")),
            max_time_diff=float(sync.get("max_time_diff", 0.05)),
            gt_offset=float(sync.get("gt_offset", 0.0)),
            estimation_offset=float(sync.get("estimation_offset", 0.0)),
            image_offset=float(sync.get("image_offset", 0.0)),
            alignment=str(trajectory.get("alignment", "none")),
            trajectory_view=str(trajectory.get("view", "xy")),
            playback_mode=str(playback.get("mode", "speed")),
            playback_rate=float(playback.get("rate", 1.0)),
            playback_fps=float(playback.get("fps_limit", 60.0)),
            frame_policy=str(playback.get("frame_policy", "realtime-skip")),
            preview_scale=str(image.get("preview_scale", "full")),
            loop=bool(playback.get("loop", False)),
            preload_limit_mb=int(bag_settings.get("preload_limit_mb", 512)),
            decoded_cache_limit_mb=int(
                bag_settings.get("decoded_cache_limit_mb", 512)
            ),
        )
        if config.sync_mode not in {"auto", "absolute", "relative"}:
            raise ValueError(f"Invalid synchronization mode: {config.sync_mode}")
        if config.alignment not in {"none", "origin", "se3"}:
            raise ValueError(f"Invalid alignment mode: {config.alignment}")
        if config.trajectory_view not in {"xy", "xz", "yz", "xyz"}:
            raise ValueError(f"Invalid trajectory view: {config.trajectory_view}")
        if config.playback_mode not in {"speed", "fps", "max"}:
            raise ValueError(f"Invalid playback mode: {config.playback_mode}")
        if config.frame_policy not in {"realtime-skip", "every-frame"}:
            raise ValueError(f"Invalid frame policy: {config.frame_policy}")
        if config.preview_scale not in {"full", "half", "quarter"}:
            raise ValueError(f"Invalid preview scale: {config.preview_scale}")
        if (
            config.max_time_diff < 0
            or config.playback_rate <= 0
            or config.playback_fps <= 0
            or config.preload_limit_mb <= 0
            or config.decoded_cache_limit_mb <= 0
        ):
            raise ValueError("Session numeric settings are out of range")
        return config


def load_session(path: str | Path) -> SessionConfig:
    session_path = Path(path).expanduser()
    if not session_path.is_file():
        raise FileNotFoundError(f"Session file does not exist: {session_path}")
    with session_path.open("r", encoding="utf-8") as stream:
        data = yaml.safe_load(stream)
    return SessionConfig.from_dict(data)


def save_session(path: str | Path, config: SessionConfig) -> None:
    session_path = Path(path).expanduser()
    session_path.parent.mkdir(parents=True, exist_ok=True)
    with session_path.open("w", encoding="utf-8") as stream:
        yaml.safe_dump(config.to_dict(), stream, sort_keys=False)
