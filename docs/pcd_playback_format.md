# LIO-SAM PCD Playback Format V1

`playback/` is published only after the exporter finishes every file. Consumers
must require the `READY` marker and `metadata.json.status == "complete"`.

```text
playback/
  metadata.json
  keyframes.csv
  READY
  keyframes/
    000000_corner.pcd
    000000_surf.pcd
```

## Metadata

Required V1 values:

```json
{
  "format_version": 1,
  "status": "complete",
  "timestamp_source": "lidar_header_stamp",
  "timestamp_unit": "nanoseconds",
  "point_cloud_frame": "keyframe_local",
  "pose_transform": "T_map_keyframe",
  "pose_rotation": "quaternion_xyzw",
  "pose_type": "final_optimized_at_export",
  "pcd_version": "0.7",
  "pcd_encoding": "binary",
  "keyframe_count": 282
}
```

`pose_parent_frame` and `pose_child_frame` record the configured LIO-SAM map
and LiDAR frame names. Timestamps are LiDAR message header stamps, not rosbag
database record timestamps.

## Keyframe CSV

The header and order are fixed:

```csv
keyframe_id,lidar_timestamp_ns,tx,ty,tz,qx,qy,qz,qw,roll,pitch,yaw,corner_file,surf_file,corner_points,surf_points
```

- `keyframe_id` is contiguous and zero-based.
- `lidar_timestamp_ns` is non-decreasing.
- Quaternion `qx,qy,qz,qw` is authoritative; RPY is diagnostic.
- Pose is `T_map_keyframe`.
- PCD paths are relative to `playback/` and cannot escape that directory.
- Corner and Surf clouds are local feature clouds before the map pose.

The display transform is:

```text
p_display = T_alignment * T_map_keyframe * p_local
```

## Point Clouds

The exporter writes PCD v0.7 binary with `x y z intensity`. The GUI reader also
accepts V0.7 ASCII and optional intensity. `binary_compressed` is not supported
in V1.

This format stores final optimized poses at export time. It does not contain
pose revision history and cannot reproduce the map jump at loop-closure time.
