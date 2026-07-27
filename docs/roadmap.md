# TUM Bag GUI Future Roadmap

## Current Priority

目前以 Ubuntu 22.04、ROS2 Humble 與 WSL2/WSLg 版本為主要開發環境。先完成並穩定影像播放、TUM 同步、EVO alignment、軌跡比較、session、profiler、自製 image type 與大型 Bag 記憶體控制。

跨平台原生版本尚未進入實作；待 WSL 版主要功能、操作流程、設定格式與測試介面穩定後再開始，避免同時維護兩套仍持續變動的平台行為。

## Workspace And View Architecture

未來的視窗彈出能力不綁定 Trajectory/3D，而是建立通用 Workspace/View 管理層，讓後續 Image、Metrics、效能診斷及其他長時間顯示功能都能使用相同的停靠與獨立視窗機制。

目標結構：

- `ViewManager`：註冊 View、建立 View menu，統一管理 detach、attach、鎖定及程式關閉。
- `ViewDescriptor`：以穩定 `view_id`、標題、widget 與 capability 描述顯示功能。
- `DetachedViewWindow`：真正非 Modal、無主視窗 parent 的 top-level window，主視窗與 Viewer 可同時操作。
- `ViewStateStore`：透過 QSettings 保存各 View 的停靠狀態、位置、尺寸、最大化及螢幕資訊，不寫入 session。
- View lifecycle hooks：提供 OpenGL View 在移動前後恢復 context、shader、camera 與 framebuffer；一般 Qt View 不需實作特殊行為。

共同規則：

- 每個 View widget 只建立一次，在主視窗容器與獨立視窗之間搬移，不複製 Bag、PCD、trajectory 或 cache。
- 關閉獨立 View 預設重新停靠；關閉 MainWindow 才統一停止 worker、關閉所有 View 並結束 App。
- 一般狀態下主視窗與獨立 View 可同時操作；Bag 載入與錄影只鎖定會破壞資料一致性或輸出解析度的控制。
- 視窗位置落在不存在的螢幕時自動移回有效螢幕，Windows、Linux 與 WSLg 使用一致行為。
- Input Setup、Recording Settings、file chooser 與錯誤確認仍維持短暫 Dialog，不納入 Workspace。

導入順序：

1. **完成**：建立最小 `gui/workspace/`，先保留現有檔案位置，避免一次性 import 搬移。
2. **WSLg 完成、原生平台待驗收**：Trajectory/3D 已成為第一個通用 View 並取代專用 floating dock；parentless/non-modal 雙視窗操作、OpenGL、重新停靠與 shutdown 已在 WSLg 驗收，仍需 Windows 與原生 Linux 人工驗收。
3. 將 Image View 接入相同機制，確認多螢幕、截圖、錄影與關閉流程。
4. 依實際需求開放 Metrics、Timeline、Profiler 等 View capability。
5. 新顯示功能一律註冊至 ViewManager；既有 GUI 檔案在修改時再逐步整理至 `gui/views/` 與 `gui/dialogs/`。

## Recording Evolution

目前 3D 錄影使用 OpenGL viewport 的原生解析度。後續增加：

- `Current / 720p / 1080p / 1440p / 4K` 輸出解析度，穩定後再開放偶數寬高的 Custom。
- 使用 OpenGL offscreen framebuffer 直接以目標解析度 render，不以低解析度畫面放大冒充。
- 可選擇依輸出解析度縮放 GT/EST 線寬、point size 與 overlay。
- 保持 camera 構圖並依輸出 aspect ratio 擴展視野；不靜默裁切。
- 解析度變更後強制重新執行 RAM probe；4K 顯示 GPU、RAM、編碼時間與檔案大小警告。
- 啟動前檢查 framebuffer/texture 上限；不支援時停用該解析度並提供原因。

## Cross-Platform Direction

目標是在 Windows 與 Linux 原生執行 GUI，不要求主機安裝完整 ROS2。現有 ROS2 backend 保留作為相容模式，新增平台無關的 Bag backend interface。

預定 backend：

- `RosbagsBackend`：預設跨平台 reader，以純 Python 讀取 sqlite3/MCAP、CDR 與標準 ROS2 image messages。
- `Ros2Backend`：保留 `rosbag2_py`、`rclpy` 與 `cv_bridge`，支援既有 ROS workspace 和特殊 message package。
- `PortableCacheBackend`：讀取 GUI 專用 cache，提供最快的重開與真正 frame seek。

GUI、TUM parser、同步、association、alignment、播放、cache 與 profiler 不直接 import ROS；ROS 相依集中在 backend。

## Planned Phases

1. **Backend boundary**
   - 在現有 WSL package 內定義語言中立的 topic、frame metadata、payload、progress、cancel 與錯誤介面。
   - 先讓現有 `Ros2Backend` 通過相同 contract tests，不改變 GUI 行為。

2. **ROS-independent reader**
   - 加入 `RosbagsBackend`，支援標準 Raw Image、CompressedImage 與 topic filtering。
   - 自製 type 由 TSV 指向 `.msg`/IDL definition，在執行時註冊，不依賴已 source 的 ROS workspace。
   - 遇到不支援的 serialization 或 type 時提供明確訊息，允許改用 `Ros2Backend`。

3. **Portable high-speed cache**
   - 第一次讀 Bag 時可選擇建立 `images.bin` 與 `images.idx`，連續保存原始 JPEG/PNG payload、offset、size、timestamp、topic/type 與來源識別資訊。
   - 使用 memory mapping 實作跨平台任意 frame seek，不重新壓縮影像。
   - cache 具有 format version、完整性檢查、來源 Bag 變更偵測，可刪除並重建。

4. **Native Windows/Linux distribution**
   - 提供 PowerShell 與 Linux launcher、平台路徑處理及依賴檢查。
   - 建立 Windows/Linux CI，執行相同 backend、session、decode 與 GUI smoke tests。
   - OpenGL texture renderer 維持 optional，無可用 context 時退回 QPixmap renderer。

5. **Optional format evolution**
   - 評估將大型或長期保存資料轉成 MCAP，以利用其 schema 與索引能力。
   - Docker ROS2 backend 僅作特殊相容方案，不作為原生 GUI 的必要條件。

## Start Criteria

開始跨平台實作前，WSL 版需達成：

- 核心 GUI 工作流程與 session schema 穩定。
- Bag、同步、alignment、播放與 profiler regression tests 持續通過。
- 至少一組 Raw、一組 CompressedImage 與一組自製 type 真實資料完成驗收。
- 大型 Bag 的 RAM、取消、錯誤恢復與效能行為已有可重現基準。

## Acceptance Targets

- Windows 與 Linux 使用相同 session、TSV、portable cache 與 profiler 格式。
- 標準 Image/CompressedImage 不需安裝 ROS2 即可讀取。
- 自製 type 可由 message definition 載入；特殊情況仍可切回 ROS2 backend。
- portable cache 支援完整 seek，讀取結果與原 Bag timestamp/payload 一致。
- 未啟用 OpenGL、portable cache 或 ROS2 backend 時，不影響其他正常路徑。
