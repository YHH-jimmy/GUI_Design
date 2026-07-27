# TUM + ROS2 Bag 影像同步比較 GUI

這是一套獨立桌面研究工具，以 ROS2 bag 影像或 LIO-SAM keyframe 為播放主軸，
同步比較 GT 與 Estimation TUM 軌跡。除影像、軌跡與平移誤差統計外，也可逐幀累加
Corner/Surf PCD，顯示 final-optimized 地圖形成過程。

## 支援環境

- Ubuntu 22.04 或 WSL2 Ubuntu 22.04 + WSLg
- ROS2 Humble、sqlite3 rosbag
- `sensor_msgs/msg/Image`、`sensor_msgs/msg/CompressedImage`，以及 TSV 映射的自製 image type
- Python 3.10、PySide6、pyqtgraph、PyOpenGL、NumPy、OpenCV、PyYAML

## 安裝

將此 package 放入 ROS2 workspace：

```bash
mkdir -p ~/ros2_ws/src
cd ~/ros2_ws/src
git clone --branch tum_bag_gui_v1 \
  https://github.com/YHH-jimmy/GUI_Design.git tum_bag_gui
cd tum_bag_gui
./install_dependencies.sh
```

`install_dependencies.sh` 負責完整 bootstrap，不要求事先安裝 ROS2。它會確認 Ubuntu
22.04/WSL 22.04 與 CPU 架構、取得 `sudo` 權限、在需要時設定官方 ROS2 apt
repository、安裝 ROS2 Humble/rosbag/cv_bridge/colcon/GUI system packages、建立
使用 `--system-site-packages` 的 `.venv`、安裝 Python requirements、執行
`colcon build --packages-select tum_bag_gui --symlink-install`，最後驗證所有 import、
CLI 與 launcher。

安裝器可重複執行。純檢查或略過 workspace build：

```bash
./install_dependencies.sh --check
./install_dependencies.sh --skip-build
./install_dependencies.sh --help
```

`.venv` 會沿用 ROS2 apt 提供的 `rclpy`、`rosbag2_py` 與 `cv_bridge`。啟動器會停用
user-site packages，避免使用者層 NumPy 與 ROS2 OpenCV ABI 衝突；ROS modules
只由 apt 安裝，不會由 pip 安裝。若沒有 `DISPLAY`/`WAYLAND_DISPLAY`，安裝仍可完成，
但最後會清楚標示 GUI 實際啟動尚未驗證。

也可由 workspace 建置：

```bash
cd ~/ros2_ws
source /opt/ros/humble/setup.bash
colcon build --packages-select tum_bag_gui
```

## 啟動

```bash
cd ~/ros2_ws/src/tum_bag_gui
./run_tum_bag_gui.sh --check
./run_tum_bag_gui.sh
```

指定資料：

```bash
./run_tum_bag_gui.sh \
  --gt /mnt/d/data/door_02_gt_tum.txt \
  --est /mnt/d/result/A_baseline/estimated.tum \
  --bag /mnt/d/data/door_02_ros2_humble_v5 \
  --image-topic /camera/color/image_raw \
  --custom-image-types ./config/custom_image_types.tsv \
  --sync-mode auto \
  --alignment se3 \
  --trajectory-view xyz \
  --max-time-diff 0.05 \
  --preload-limit-mb 512 \
  --decoded-cache-limit-mb 512 \
  --pcd-playback /mnt/d/result/run/08_pointcloud/playback \
  --pcd-cache-limit-mb 256 \
  --map-quality auto \
  --map-max-points 2000000 \
  --playback-mode speed \
  --playback-rate 5 \
  --frame-policy realtime-skip \
  --preview-scale full
```

所有 CLI 參數皆可省略，會開啟空白 GUI。`--session session.yaml` 可載入工作階段；完整參數請執行 `./run_tum_bag_gui.sh --help`。

## 啟動畫面

一般 GUI 啟動時會先顯示 TUM Bag GUI 封面與細進度條，再檢查 OpenGL、ROS 與其他必要 Python 模組，並於背景載入主視窗。也就是說，正常啟動仍會做環境檢查，但封面會先出現；檢查失敗時會顯示可理解的錯誤。需要完整的終端環境報告時請明確執行 `./run_tum_bag_gui.sh --check`。啟動過快時封面至少保留約一秒；Bag 或 PCD 的實際背景讀取則在主視窗出現後，以摘要列的真實進度與 Cancel 控制顯示。封面資產位於 `tum_bag_gui/assets/tum_bag_gui_cover.png`。

在 Trajectory 面板的 `Scene...` 可設定 3D 背景色、Grid 顏色與透明度、Auto 或固定格距、XY/XZ/YZ Grid 平面與 offset；這些選項會保存在 YAML session。

## Performance Profiler

Profiler 完全選用；一般啟動不建立 profiler、不呼叫 profiling clock，也不產生 performance 檔案：

```bash
./run_tum_bag_gui.sh
```

完整 profiling 使用：

```bash
./run_tum_bag_gui.sh --profile
# 等同：
./run_tum_bag_gui.sh --profile-level detailed
```

只需要各類 expensive operation 的總耗時彙整時可使用：

```bash
./run_tum_bag_gui.sh --profile-level basic
```

Profiler 涵蓋 image topic scan、frame index、image decode、TUM parse、Synchronizer
construction，以及 PCD index load、keyframe read/transform 與 map rebuild。
每次 detailed frame-index load 完成後會立即在 console 顯示 frames、total、average、median、P95、
min、max、population std 與 throughput，並輸出：

```text
logs/performance/performance_YYYYMMDD_HHMMSS.json
logs/performance/performance_YYYYMMDD_HHMMSS_build_frame_index_001.csv
```

同一 GUI session 再次載入 bag/topic 時，CSV run number 依序增加。basic 不產生逐幀 CSV。
JSON/CSV 的 C++ 相容格式與統計定義請參考
[`docs/performance_profile_format.md`](docs/performance_profile_format.md)；正式 schema 是
[`config/performance_profile.schema.json`](config/performance_profile.schema.json)。

後續 Windows/Linux 原生支援、ROS-independent `rosbags` backend 與 portable
`images.bin`/`images.idx` cache 的分階段方向，記錄於
[`docs/roadmap.md`](docs/roadmap.md)。目前仍以完成及穩定 WSL2/WSLg 版本為優先，
跨平台工作待核心功能與介面穩定後再開始。

Windows PowerShell 可透過 WSLg 啟動：

```powershell
wsl -d Ubuntu-22.04 bash -lc "cd ~/ros2_ws/src/tum_bag_gui && ./run_tum_bag_gui.sh"
```

## Dataset 根目錄

Inputs 區最上方的 Dataset 下拉選單管理常用資料根目錄。第一次使用資料夾按鈕新增
root；可將目前項目設為預設，或在管理視窗中新增、重新命名、變更位置、開啟及移除
紀錄。移除只影響清單，不會刪除任何實體資料。

程式啟動時選取預設 Dataset。GT 與 ROS2 Bag 的 Browse 對話框都從目前 Dataset
root 開啟，但不掃描、不依檔名配對，也不自動選擇任何檔案。切換 Dataset 會清除
目前 GT 與 Bag 的輸入和載入狀態，保留 Estimation；已有載入資料時會先確認，Bag
掃描或建立索引期間則停用 Dataset 控制。

清單是本機設定，不寫入 session 或 Git repository：

```text
~/.config/tum_bag_gui/datasets.yaml
```

遵循 `XDG_CONFIG_HOME`，也可用 `TUM_BAG_GUI_DATASET_CONFIG` 指定其他設定檔位置。
不存在的 root 會標記為 `Missing`，使用者可在管理視窗修正路徑。

## 輸入與同步

TUM 每行格式：

```text
timestamp tx ty tz qx qy qz qw
```

parser 會略過空行與 `#` 註解，驗證欄位、有限浮點數、重複 timestamp，最後依 timestamp 排序。幾乎全部 quaternion 都是 `[0, 0, 0, 1]` 時標示為 position-only；V1 不計算 rotation error。

影像時間優先採用有效 message header stamp，否則使用 bag record timestamp。所有來源先正規化到共同模式，再套用 GT、EST、Image、PCD offset：

- `absolute`：保留原始時間。
- `relative`：各來源減去自己的第一筆時間。
- `auto`：所有已載入來源的 absolute 時間區間有共同重疊時使用 absolute，否則使用 relative。

association 只使用正規化並加上 offset 後的時間，以 `numpy.searchsorted` 尋找最近 pose；時間差超過 `max_time_diff` 就顯示 `NO MATCH`。offset 改動後會立即重新計算。

## 自製 ROS2 Image Type

GUI 的 `Custom type TSV` 可選擇一份欄位映射表；預設範本是
[`config/custom_image_types.tsv`](config/custom_image_types.tsv)。每列代表一個 ROS2 message type，欄位路徑可使用點號讀取巢狀 message，例如 `image.data` 或 `camera.header.stamp`。

| 欄位 | 用途 |
|---|---|
| `message_type` | 完整 type，例如 `my_camera_msgs/msg/GrayFrame` |
| `payload_kind` | `raw` 或 `compressed` |
| `data_field` | raw bytes 或 JPEG/PNG bytes 的欄位路徑 |
| `encoding_field` | raw encoding 欄位；也可留空改用 `fixed_encoding` |
| `width_field`, `height_field` | raw 影像尺寸欄位 |
| `step_field` | 可選的每列 byte 數，留空時依寬度與 encoding 計算 |
| `bigendian_field` | 可選，供 16-bit raw 影像使用 |
| `timestamp_field` | 可選；ROS Time 或數值時間戳，留空則使用 bag timestamp |
| `timestamp_unit` | 數值時間戳的 `sec`、`ms`、`us` 或 `ns`；ROS Time 留空 |
| `fixed_encoding` | 固定 raw encoding，例如 `mono8` 或 `16UC1` |

raw 範例：

```tsv
message_type	payload_kind	data_field	encoding_field	width_field	height_field	step_field	bigendian_field	timestamp_field	timestamp_unit	fixed_encoding
my_camera_msgs/msg/GrayFrame	raw	image.data		image.width	image.height	image.step	image.is_bigendian	header.stamp		mono8
```

compressed 範例：

```tsv
message_type	payload_kind	data_field	encoding_field	width_field	height_field	step_field	bigendian_field	timestamp_field	timestamp_unit	fixed_encoding
my_camera_msgs/msg/JpegFrame	compressed	jpeg_data						capture_time_ns	ns	
```

自製 `.msg` 所屬 package 必須先由 ROS2 workspace 建置並 source，使 `rosidl_runtime_py` 能取得該 message class。TSV 負責描述欄位，不會嘗試從 CDR bytes 猜測未知的 message schema。修改 TSV 後重新按 `Scan Topics`，符合映射的自製 topic 就會出現在預覽清單。

raw 解碼支援 `bgr8`、`rgb8`、`mono8`、`bgra8`、`rgba8`、`16UC1` 與 `mono16`；compressed bytes 支援 OpenCV 可解碼的 JPEG/PNG 等格式。灰階影像會轉為三通道顯示，保留原始亮度。

Alignment 選項：

- `none`：保留原始座標。
- `origin`：只將 EST 第一個位置平移至 GT 第一個位置。
- `se3`：等效 EVO `evo_ape ... -a` 的 Umeyama 對齊；使用 timestamp-associated poses 估算單一 3D 旋轉與平移，scale 固定為 1。

`se3` 至少需要 3 組有效且非退化的 GT/EST 配對。配對不足或軌跡共線時會顯示明確錯誤，不會自動改用其他 alignment。

## 軌跡視圖

軌跡面板的 View 選單支援：

- `XY`：水平 X、垂直 Y。
- `XZ`：水平 X、垂直 Z。
- `YZ`：水平 Y、垂直 Z。
- `Free 3D`（CLI `xyz`）：可旋轉、平移與縮放的 OpenGL 3D 視圖。
- `Top`：固定俯視的 OpenGL 3D 視圖。
- `Third`：固定斜後方的 OpenGL 3D 視圖。

所有視圖都包含完整 GT/EST、已播放 history、當前位置、起終點與 error line。切換視圖不會重建軌跡圖層，session 也會保存目前 view。

主選單 `View → Detach Trajectory / 3D View` 可將整個面板搬到真正獨立、非 Modal 的 top-level window；主視窗與 Viewer 可同時操作，Viewer 也能自由移動、縮放、最大化或放到第二個螢幕。關閉 Viewer 會將同一個面板放回主視窗，關閉主視窗才會結束 App。程式不複製 PCD/cache，位置、尺寸、最大化與螢幕狀態由通用 ViewManager 使用本機 QSettings 保存；錄影期間會鎖定 View 尺寸與 detach 狀態。

在 `Free 3D`、`Top` 或 `Third` 的 Point Cloud 畫面按右鍵，可選擇 `Save screenshot...`，將目前視角、Corner/Surf、GT/EST/LIO、格線、背景與使用者外觀設定保存為 PNG。Launcher 的預設位置為專案 `screenshots/`，實際輸出位置仍可在儲存對話框中修改。

3D 顏色圖例預設顯示於右上角，只列出目前有資料且正在顯示的 GT、EST、Corner、
Surf、LIO 與 Error 圖層。可在 `3D Scene Settings` 或 3D 畫面右鍵選單中關閉圖例，
並切換左上、右上、右下或左下位置。即時 3D、PNG 截圖與 MP4 錄影共用同一組內容、
顏色與位置；錄影時間戳遇到左上圖例時會自動避讓，session 也會保存圖例設定。

`Display frame` 可選 `Native` 或 `NED to ENU (Z-up)`。後者只改變顯示座標，
使用 `x_enu=y_ned`、`y_enu=x_ned`、`z_enu=-z_ned`，並同時套用 GT、EST、
LIO trajectory、Corner 與 Surf；原始資料、同步及 alignment 結果不會被修改。
session 會保存這項設定，舊 session 預設使用 `Native`。

`Follow` 可選 `EST` 或 `GT`。2D 視圖維持目前 zoom 並將中心移到 target；3D
視圖維持 distance，Top/Third 也會保留各自固定角度。只要使用者拖曳、旋轉、平移或
滾輪縮放任一視圖，Follow 就會關閉，直到再次手動開啟。若該 frame 沒有 matched pose，
會維持最後一個有效位置。

GT、EST、Corner 與 Surf 都有獨立色票可選色。GT/EST 可在 2D 投影中選擇實線、虛線、
點線或點畫線；OpenGL 3D 受 line strip 限制，線型仍以實線顯示，但顏色會同步。這些
外觀設定會寫入 session。

## Input Setup

主視窗只保留一列輸入摘要與 `Input Setup` 按鈕，Dataset、GT/EST、ROS2 Bag、
Image topic、Custom type TSV、PCD playback、同步 offset 與 cache 上限集中在
獨立視窗管理。編輯期間設定不會立即影響目前播放內容：

- `Cancel`：放棄草稿並恢復開啟視窗前的設定。
- `Scan Topics`：只讀取 metadata 與 topic registry，不讀取影像 payload 或建立 frame index。
- 預覽清單會列出所有 topic 的 type、message count、Raw/Compressed/Custom format 與支援狀態；只有 `Supported` 可選。
- `Apply and Load`：有 Bag 時必須先 Scan 並選取一個 `Supported` topic，才建立影像 index 與載入 PCD；不會自動選第一個 topic。
- `Force Reload`：先釋放舊的 image serialized/decoded cache、PCD cache 與累積地圖，再強制重讀影像 frame index 與 PCD playback；即使路徑未變也會執行。

Bag 或 PCD 載入期間，主視窗摘要列會顯示進度與 `Cancel`，其他操作仍依載入鎖定
規則停用。載入完成後摘要會顯示目前 Dataset、影像 topic/frame 數、PCD
keyframe 數與同步模式。

## LIO-SAM PCD Playback

PCD playback 可由 GUI 的 `PCD playback` 選擇 `playback/`，或選擇其上一層
`save_map` 輸出目錄。也可直接啟動：

```bash
./run_tum_bag_gui.sh \
  --pcd-playback /mnt/d/result/run/08_pointcloud/playback \
  --pcd-cache-limit-mb 256 \
  --map-quality auto
```

載入器要求 `metadata.json`、`keyframes.csv`、`READY` 與 keyframe PCD 全部存在，
並驗證連續 ID、非遞減 LiDAR timestamp、安全相對路徑及 CSV/PCD point count。
支援 PCD v0.7 ASCII 與 binary，至少需要有限的 XYZ，intensity 可選；
`binary_compressed` V1 不支援。

有影像時由影像 normalized sync time 驅動，累加所有已到期 keyframe；只有 PCD
時則由 LiDAR keyframe timestamp 驅動。拖曳時間軸會在 worker thread 重建
`0..target`，Realtime skip 可略過畫面但不會漏加中間 keyframe。匯出 pose 定義為
`T_map_keyframe`，顯示點的轉換順序固定為：

```text
p_display = T_alignment * T_map_keyframe * p_local
```

XYZ 視圖可切換 Corner、Surf 與 LIO trajectory，地圖品質可選 Auto、Full、
0.1/0.2/0.5 m voxel。Auto 預設保留最多 2,000,000 顯示點，依序提高 voxel
直到落入上限；Full 超限會停止並警告，避免 OOM。PCD LRU 預設 256 MB，與影像
serialized/decoded cache 完全分離。`Use as EST` 會明確以 LIO pose 替換 Estimation；
已有 EST 時會先詢問，不會自動覆寫。

此播放顯示的是 save_map 匯出時的最終最佳化 pose，不保存 pose revision history，
因此不會重現 loop closure 發生瞬間的地圖跳動。
完整欄位契約見
[`docs/pcd_playback_format.md`](docs/pcd_playback_format.md)。

## 記憶體與 Seek

frame metadata、serialized payload cache、decoded image cache 分開管理，不會預先解碼全部影像。serialized preload 與 decoded LRU 預設各自限制為 512 MB，可分別以 `--preload-limit-mb` 與 `--decoded-cache-limit-mb` 調整。

Playback 區顯示 `Source FPS`、`Target FPS`、`Processing FPS` 與 `Display Hz`。Source 依影像 timestamp 的中位 frame interval 計算；Processing 使用最近兩秒送入 GUI 的影格更新率；Display Hz 取目前視窗所在螢幕由 Qt 回報的更新率。Processing FPS 不等同於 OpenGL 完成呈現的 FPS。播放模式包括：

- `Speed x`：輸入 0.01–1000 倍；`Realtime skip` 落後時跳到目前時間應顯示的 frame，`Every frame` 則保證逐幀顯示。
- `FPS limit`：輸入 1–1000 FPS，固定顯示上限並依序播放每幀。
- `Max`：不加入人為等待，以目前 I/O、解碼與 GUI 能力播放。

Preview 可選 Full、1/2、1/4。完整預載模式使用三個 worker 和最多六個 bounded decode jobs，預取後續約兩秒；streaming mode 僅使用單 worker 順序前進。切換 preview 會清除 decoded cache，不會混用不同解析度。

選擇 image topic 並按下 Load 後，GUI 會顯示建立 frame index 的進度，包括已讀幀數、metadata 預估總幀數、百分比與累積 serialized payload MB。舊版 bag 若未提供 topic message count，進度條會改為不確定模式，但幀數與 MB 仍持續更新。

掃描或建立 frame index 時，其他輸入、同步、軌跡與播放控制會鎖定，只保留進度、Cancel 與視窗關閉；成功、失敗或取消後都會恢復。frame index 與 streaming reader 使用 ROS2 `StorageFilter` 只傳遞選定 topic。

- selected topic 總 payload 未超限：serialized data 完整預載，可任意 seek。
- 超過限制：清空預載 payload，切換 `Streaming / limited seek`，只提供播放、下一張、回到第一張與 loop；上一張、最後一張與 timeline seek 停用。

Streaming mode 只依 `rosbag2_py.SequentialReader` 向前讀取；回到第一張會重新開啟 reader，不宣稱具有資料庫隨機存取能力。decoded cache 以 byte 數限制並使用 LRU 回收，任何單張超過限制的影像都不會加入快取。

## 3D 錄影

在 `Recording → Record 3D playback...` 可將目前的 Free 3D、Top 或 Third 視角輸出為 MP4。V1 只錄製 OpenGL 場景中的 PCD、GT/EST、LIO trajectory、Grid 與 Axis，不包含 ROS2 Bag 相機畫面或 GUI 控制項。

Camera mode 可選 `Fixed view`、`Follow EST` 或 `Follow GT`。Fixed 會鎖定目前視角；Follow 保留目前 distance、elevation 與 azimuth，只依 Display Frame 移動 camera center。開始時會快照並鎖定目前顏色、線寬、點大小、圖層 visibility、display frame、alignment、場景與地圖品質，結束後恢復原 Follow 設定。

Video quality 提供 High（CRF 16）、Balanced（CRF 20）與 Compact（CRF 26）。另可選完整 timeline 或從目前 frame 到結尾、1–240 FPS、播放倍率及 frame/time overlay。輸出採離線逐幀 render，因此影片 FPS 不受螢幕 `Display Hz` 限制；系統較慢時只會增加輸出時間，不會漏掉中間 PCD keyframe。

開始按鈕需先通過 `Check Memory`。檢查會依目前 viewport 計算 RGBA framebuffer、轉換 buffer、FFmpeg buffer 與固定三幀 queue，讀取 Linux/WSL 可用 RAM 後，以匿名 `mmap` 實際配置、觸碰並釋放同等大小。錄影期間 queue 維持最多三幀，encoder 落後時暫停 render，避免 RAM 隨影片長度成長。

輸出位置可在錄影視窗使用 `Browse...` 自行選擇；launcher 的預設目錄是專案內的 `record_video/`。輸出使用 FFmpeg H.264；`install_dependencies.sh` 會安裝 FFmpeg。錄製中先寫入 `.mp4.part`，成功後才發布 `.mp4`，並產生同名 JSON 保存 camera、外觀、時間範圍及輸出設定。Cancel、encoder 失敗或關閉視窗會移除未完成檔案。

## Session

File 選單可開啟、儲存或另存 YAML session。內容包含輸入路徑、image topic、自製 type TSV、同步模式、三組 offset、alignment、播放模式、倍速/FPS、frame policy、preview scale、loop、`max_time_diff` 與兩組 cache limit。新增欄位維持 version 1 optional，相容既有 session。session 中任何檔案不存在時，GUI 會顯示具體路徑。

## 測試

```bash
cd ~/ros2_ws/src/tum_bag_gui
bash -n run_tum_bag_gui.sh
bash -n install_dependencies.sh
python3 -m compileall tum_bag_gui
python3 -m pytest -q
./run_tum_bag_gui.sh --check
```

## Git 一鍵管控

[`git_control/`](git_control/README.md) 提供建立、推送、更新三個入口，預設管理
`YHH-jimmy/GUI_Design` 的 `tum_bag_gui_v1` 分支：

```bash
./git_control/create.sh
./git_control/push.sh "Describe the change"
./git_control/update.sh
```

`push.sh` 會在 commit 前顯示並確認變更，阻擋 ROS Bag、sqlite/mcap 研究資料及超過
50 MB 的檔案；認證交由 Git Credential Manager、SSH 或使用者既有 Git 設定處理，
不會在專案內保存 token。

## 常見問題

- `No module named rosbag2_py`：先 source ROS2 Humble，或使用正式啟動器。
- `No module named cv_bridge`：安裝 `ros-humble-cv-bridge`，不要以 pip 安裝未知版本。
- `Could not connect to display`：確認 WSLg 已啟用，且 `DISPLAY` 或 `WAYLAND_DISPLAY` 存在。
- `Qt xcb plugin error`：優先更新 WSLg；確認未混用 Windows Qt 與 WSL Python。
- `Bag has no image topics`：標準 type 可直接使用；自製 type 請在 TSV 新增映射並重新 Scan。
- `TUM timestamps do not overlap`：使用 auto/relative，或調整三組 offset。
- `All poses are NO MATCH`：檢查 sync mode、offset 與 `max_time_diff`。
- `Image encoding is unsupported`：V1 支援 bgr8、rgb8、mono8、bgra8、rgba8、16UC1、mono16。
- `WSL GUI does not open`：從 Windows 執行 `wsl --update` 後重啟 WSL，再執行 `--check`。

## 已知限制

V1 顯示單一相機 topic 與 XY/XZ/YZ/XYZ 軌跡，只計算 translation error，支援 none、origin 與固定尺度的 EVO-style SE(3) alignment。沒有點雲、Sim(3) scale correction、rotation error、影片匯出、ROS topic 發布或 RViz plugin。大型 topic 的任意 seek 刻意停用以避免 OOM。

## 專案結構

- `tum_bag_gui/tum`：TUM parser、trajectory、association、alignment
- `tum_bag_gui/bag`：topic 掃描、metadata index、bounded cache、image decoder
- `tum_bag_gui/core`：時間正規化、同步、誤差、播放與 session
- `tum_bag_gui/gui`：PySide6 panels 與主視窗
- `tests`：純資料層與 ROS message 解碼測試
