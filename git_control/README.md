# Git 一鍵管控

此資料夾將 TUM Bag GUI 的 Git 操作分成建立、推送與更新三個入口。預設設定：

- Repository：`https://github.com/YHH-jimmy/GUI_Design.git`
- Branch：`tum_bag_gui_v1`
- 單一檔案上限：50 MB

## 1. 建立連線

第一次在 clone 以外的既有專案資料夾使用：

```bash
./git_control/create.sh
```

它會取得遠端 branch 的 Git metadata，但不會 checkout 或覆寫目前工作檔案。若資料夾
已經正確連到 repository，重複執行只會檢查設定。

## 2. 推送

```bash
./git_control/push.sh "Describe the change"
```

流程會顯示所有變更、等待確認、建立 commit、先 rebase 遠端更新，再 push。省略訊息時
會使用含時間的預設訊息。自動化環境可使用：

```bash
./git_control/push.sh --yes --message "Update playback controls"
```

推送前會阻擋 `.bag`、`.db3`、`.mcap`、`.sqlite*` 與超過 50 MB 的檔案。
`.gitignore` 仍是第一層保護。

## 3. 更新

```bash
./git_control/update.sh
```

更新使用 `git pull --rebase --autostash`，會暫存未提交修改、套用遠端 commit，再還原
本機修改。若同一行在本機與遠端都有修改，Git 仍可能要求人工處理 conflict。

## 狀態與進階用法

```bash
./git_control/git_project.sh status
./git_control/git_project.sh --help
```

可用環境變數覆寫預設設定：

```bash
TUM_BAG_GUI_GIT_BRANCH=my_branch ./git_control/create.sh
TUM_BAG_GUI_GIT_MAX_FILE_MB=20 ./git_control/push.sh
```

GitHub 第一次認證仍須由使用者完成，腳本不會保存 token。WSL 偵測到 Windows Git 時，
push 預設會使用 Windows Git Credential Manager；設定
`TUM_BAG_GUI_USE_WINDOWS_GIT=0` 可強制使用 WSL Git。
