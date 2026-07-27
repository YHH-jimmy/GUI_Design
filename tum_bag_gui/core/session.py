from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
import re

import yaml

from .appearance import (
    DEFAULT_CORNER_COLOR,
    DEFAULT_ESTIMATION_COLOR,
    DEFAULT_GT_COLOR,
    DEFAULT_SCENE_BACKGROUND_COLOR,
    DEFAULT_SCENE_GRID_COLOR,
    DEFAULT_SURF_COLOR,
)


@dataclass
class SessionConfig:
    gt: str | None = None
    estimation: str | None = None
    bag: str | None = None
    image_topic: str | None = None
    custom_image_types: str | None = None
    pcd_playback: str | None = None
    sync_mode: str = "auto"
    max_time_diff: float = 0.05
    gt_offset: float = 0.0
    estimation_offset: float = 0.0
    image_offset: float = 0.0
    pcd_offset: float = 0.0
    alignment: str = "none"
    trajectory_view: str = "xy"
    display_frame: str = "native"
    follow_enabled: bool = False
    follow_target: str = "estimation"
    gt_color: str = DEFAULT_GT_COLOR
    estimation_color: str = DEFAULT_ESTIMATION_COLOR
    gt_line_style: str = "solid"
    estimation_line_style: str = "solid"
    gt_line_width: float = 1.0
    estimation_line_width: float = 1.0
    playback_mode: str = "speed"
    playback_rate: float = 1.0
    playback_fps: float = 60.0
    frame_policy: str = "realtime-skip"
    preview_scale: str = "full"
    loop: bool = False
    preload_limit_mb: int = 512
    decoded_cache_limit_mb: int = 512
    pcd_cache_limit_mb: int = 256
    map_quality: str = "auto"
    map_max_points: int = 2_000_000
    map_point_size: float = 2.0
    show_corner: bool = True
    show_surf: bool = True
    show_lio_trajectory: bool = True
    pcd_as_est: bool = False
    corner_color: str = DEFAULT_CORNER_COLOR
    surf_color: str = DEFAULT_SURF_COLOR
    scene_background_color: str = DEFAULT_SCENE_BACKGROUND_COLOR
    scene_grid_color: str = DEFAULT_SCENE_GRID_COLOR
    scene_grid_alpha: float = 0.35
    scene_grid_spacing: float | None = None
    scene_grid_plane: str = "xy"
    scene_grid_offset: float = 0.0
    legend_enabled: bool = True
    legend_position: str = "top-right"

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": 1,
            "files": {
                "gt": self.gt,
                "estimation": self.estimation,
                "bag": self.bag,
                "image_topic": self.image_topic,
                "custom_image_types": self.custom_image_types,
                "pcd_playback": self.pcd_playback,
            },
            "synchronization": {
                "mode": self.sync_mode,
                "max_time_diff": self.max_time_diff,
                "gt_offset": self.gt_offset,
                "estimation_offset": self.estimation_offset,
                "image_offset": self.image_offset,
                "pcd_offset": self.pcd_offset,
            },
            "trajectory": {
                "alignment": self.alignment,
                "view": self.trajectory_view,
                "display_frame": self.display_frame,
                "follow_enabled": self.follow_enabled,
                "follow_target": self.follow_target,
                "gt_color": self.gt_color,
                "estimation_color": self.estimation_color,
                "gt_line_style": self.gt_line_style,
                "estimation_line_style": self.estimation_line_style,
                "gt_line_width": self.gt_line_width,
                "estimation_line_width": self.estimation_line_width,
            },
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
            "pointcloud": {
                "cache_limit_mb": self.pcd_cache_limit_mb,
                "quality": self.map_quality,
                "max_points": self.map_max_points,
                "point_size": self.map_point_size,
                "show_corner": self.show_corner,
                "show_surf": self.show_surf,
                "show_lio_trajectory": self.show_lio_trajectory,
                "use_as_est": self.pcd_as_est,
                "corner_color": self.corner_color,
                "surf_color": self.surf_color,
            },
            "scene": {
                "background_color": self.scene_background_color,
                "grid_color": self.scene_grid_color,
                "grid_alpha": self.scene_grid_alpha,
                "grid_spacing": self.scene_grid_spacing,
                "grid_plane": self.scene_grid_plane,
                "grid_offset": self.scene_grid_offset,
                "legend_enabled": self.legend_enabled,
                "legend_position": self.legend_position,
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
        pointcloud = data.get("pointcloud") or {}
        scene = data.get("scene") or {}
        config = cls(
            gt=files.get("gt"),
            estimation=files.get("estimation"),
            bag=files.get("bag"),
            image_topic=files.get("image_topic"),
            custom_image_types=files.get("custom_image_types"),
            pcd_playback=files.get("pcd_playback"),
            sync_mode=str(sync.get("mode", "auto")),
            max_time_diff=float(sync.get("max_time_diff", 0.05)),
            gt_offset=float(sync.get("gt_offset", 0.0)),
            estimation_offset=float(sync.get("estimation_offset", 0.0)),
            image_offset=float(sync.get("image_offset", 0.0)),
            pcd_offset=float(sync.get("pcd_offset", 0.0)),
            alignment=str(trajectory.get("alignment", "none")),
            trajectory_view=str(trajectory.get("view", "xy")),
            display_frame=str(trajectory.get("display_frame", "native")),
            follow_enabled=bool(trajectory.get("follow_enabled", False)),
            follow_target=str(trajectory.get("follow_target", "estimation")),
            gt_color=str(trajectory.get("gt_color", DEFAULT_GT_COLOR)),
            estimation_color=str(
                trajectory.get("estimation_color", DEFAULT_ESTIMATION_COLOR)
            ),
            gt_line_style=str(trajectory.get("gt_line_style", "solid")),
            estimation_line_style=str(trajectory.get("estimation_line_style", "solid")),
            gt_line_width=float(trajectory.get("gt_line_width", 1.0)),
            estimation_line_width=float(trajectory.get("estimation_line_width", 1.0)),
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
            pcd_cache_limit_mb=int(pointcloud.get("cache_limit_mb", 256)),
            map_quality=str(pointcloud.get("quality", "auto")),
            map_max_points=int(pointcloud.get("max_points", 2_000_000)),
            map_point_size=float(pointcloud.get("point_size", 2.0)),
            show_corner=bool(pointcloud.get("show_corner", True)),
            show_surf=bool(pointcloud.get("show_surf", True)),
            show_lio_trajectory=bool(pointcloud.get("show_lio_trajectory", True)),
            pcd_as_est=bool(pointcloud.get("use_as_est", False)),
            corner_color=str(pointcloud.get("corner_color", DEFAULT_CORNER_COLOR)),
            surf_color=str(pointcloud.get("surf_color", DEFAULT_SURF_COLOR)),
            scene_background_color=str(
                scene.get("background_color", DEFAULT_SCENE_BACKGROUND_COLOR)
            ),
            scene_grid_color=str(
                scene.get("grid_color", DEFAULT_SCENE_GRID_COLOR)
            ),
            scene_grid_alpha=float(scene.get("grid_alpha", 0.35)),
            scene_grid_spacing=(
                None
                if scene.get("grid_spacing") is None
                else float(scene.get("grid_spacing"))
            ),
            scene_grid_plane=str(scene.get("grid_plane", "xy")),
            scene_grid_offset=float(scene.get("grid_offset", 0.0)),
            legend_enabled=bool(scene.get("legend_enabled", True)),
            legend_position=str(scene.get("legend_position", "top-right")),
        )
        if config.sync_mode not in {"auto", "absolute", "relative"}:
            raise ValueError(f"Invalid synchronization mode: {config.sync_mode}")
        if config.alignment not in {"none", "origin", "se3"}:
            raise ValueError(f"Invalid alignment mode: {config.alignment}")
        if config.trajectory_view not in {"xy", "xz", "yz", "xyz", "top", "third"}:
            raise ValueError(f"Invalid trajectory view: {config.trajectory_view}")
        if config.display_frame not in {"native", "ned-to-enu"}:
            raise ValueError(f"Invalid display frame: {config.display_frame}")
        if config.follow_target not in {"estimation", "gt"}:
            raise ValueError(f"Invalid follow target: {config.follow_target}")
        if config.gt_line_style not in {"solid", "dash", "dot", "dash-dot"} or config.estimation_line_style not in {"solid", "dash", "dot", "dash-dot"}:
            raise ValueError("Invalid trajectory line style")
        if not 1.0 <= config.gt_line_width <= 12.0 or not 1.0 <= config.estimation_line_width <= 12.0:
            raise ValueError("Invalid trajectory line width")
        for color in (
            config.gt_color,
            config.estimation_color,
            config.corner_color,
            config.surf_color,
            config.scene_background_color,
            config.scene_grid_color,
        ):
            if not re.fullmatch(r"#[0-9A-Fa-f]{6}", color):
                raise ValueError(f"Invalid appearance color: {color}")
        if config.playback_mode not in {"speed", "fps", "max"}:
            raise ValueError(f"Invalid playback mode: {config.playback_mode}")
        if config.frame_policy not in {"realtime-skip", "every-frame"}:
            raise ValueError(f"Invalid frame policy: {config.frame_policy}")
        if config.preview_scale not in {"full", "half", "quarter"}:
            raise ValueError(f"Invalid preview scale: {config.preview_scale}")
        if config.map_quality not in {
            "auto",
            "full",
            "voxel-0.1",
            "voxel-0.2",
            "voxel-0.5",
        }:
            raise ValueError(f"Invalid map quality: {config.map_quality}")
        if (
            not 0.0 <= config.scene_grid_alpha <= 1.0
            or config.scene_grid_spacing is not None and config.scene_grid_spacing <= 0.0
            or config.scene_grid_plane not in {"xy", "xz", "yz"}
            or config.legend_position
            not in {"top-left", "top-right", "bottom-right", "bottom-left"}
        ):
            raise ValueError("Invalid 3D scene settings")
        if (
            config.max_time_diff < 0
            or config.playback_rate <= 0
            or config.playback_fps <= 0
            or config.preload_limit_mb <= 0
            or config.decoded_cache_limit_mb <= 0
            or config.pcd_cache_limit_mb <= 0
            or config.map_max_points <= 0
            or config.map_point_size <= 0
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
