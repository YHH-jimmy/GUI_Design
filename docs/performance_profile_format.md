# Performance Profile Format V1

此格式是 Python GUI 與未來 C++ 實作共用的語言中立輸出契約。正式 JSON Schema 位於
`config/performance_profile.schema.json`。

## Clock and Units

- operation 與 frame duration 使用 monotonic clock；Python 實作為 `time.perf_counter_ns()`。
- JSON duration 欄位以 `_ms` 結尾，throughput 使用 `_fps`。
- CSV 固定為 UTF-8、LF newline，header 固定為 `frame,time_ms`。
- frame 從 0 開始，對應 selected image topic 的 frame index。每個 frame interval 從上一張 selected
  image 完成後開始，包含 SequentialReader 掃過中間其他 topic 的時間，直到目前 image 的
  deserialize、metadata、cache 與 progress callback 完成。

## Statistics

- `total_elapsed_ms` 是完整 operation wall time。
- frame average、median、P95、min、max 與 std 只使用 selected frame duration。
- P95 使用 nearest-rank：排序後取 `ceil(0.95 * N) - 1`。
- std 是 population standard deviation，除數為 `N`。
- throughput 是 `frame_count / total_elapsed_seconds`。
- 沒有樣本的統計值使用 JSON `null`，count 與 total 為 0。

## Operation IDs

V1 的 operation ID 包含：

- `scan_image_topics`
- `build_frame_source`
- `decode_image`
- `parse_tum_file`
- `synchronizer_construction`
- `load_pcd_playback`
- `pcd_keyframe_transform`
- `map_rebuild`

`pcd_keyframe_transform` 包含一個 keyframe 的 Corner/Surf PCD cache lookup 或讀取、
local-to-map transform、EVO alignment 與目前品質所需的 voxel filter。
`map_rebuild` 是一次指定 target keyframe 的完整 seek/rebuild wall time。

## Compatibility

C++ writer 必須保留 `schema_version: 1`、operation ID、欄位名稱與單位。可使用不同 monotonic
clock 實作，但輸出 clock 名稱應改為對應值並在下一版 schema 正式登錄；V1 Python reader 不猜測
未登錄單位。
