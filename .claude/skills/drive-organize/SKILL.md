---
name: drive-organize
description: 大規模整理雲端硬碟(OneDrive / Google Drive)的標準流程:預覽→同意→套用、去重、合併資料夾、新檔案匯入、批次改名、批次移動、時間校正、人物資料夾跨庫合併、殘留資料夾併入分類,含 Graph API 做法與限流處理。Use when organizing cloud storage at scale — dedupe, merge folders, import new files, bulk rename, bulk move, OneDrive, Google Drive, Microsoft Graph API, delta snapshot. 觸發詞:整理雲端、去重、合併資料夾、新檔案匯入、批次改名、批次移動、重複檔案、整理照片庫。
---

# 雲端硬碟大規模整理(OneDrive / Google Drive)

已實測的整理方法。工具都在 `media-tools/`(不要重寫):`onedrive_ledger.py`(總帳)、`onedrive_dup_report.py`(重複比較)、`onedrive_set_created.py`、`onedrive_fix_times.py`、`onedrive_write_exif.py`、`onedrive_scan_internal_times.py`、`onedrive_restore_container_time.py`、`onedrive_login.py`、`gdrive_scan.py`、`gdrive_move.py`、`gdrive_to_onedrive.py`、`sync_times.py`。

使用者偏好(平行、拍攝時間、OneDrive/Google Drive 經驗、長時間任務、壓縮命名、token)以 `references/user-preferences.md` 為唯一來源(`CLAUDE.md` 只留指標與 token 規則)。

## 開工前先問
- 有哪些「受保護資料夾」(只能新增、不能刪)?哪些檔案使用者說「我自己來」?一律不碰。
- 範圍(哪個帳號、哪些資料夾)?哪些來源帳號要整理?

## 總原則
1. **預覽 → 使用者同意 → 套用。** 批次寫入前先輸出預覽 CSV;使用者明確同意才動手。使用者只對特定範圍說「直接處理」時,只在該範圍免預覽。
2. **逐筆套用**:即時查證(存在、名稱、大小仍符合)→ 執行 → 讀回核對;每筆結果即時寫入紀錄 CSV(含原父資料夾 id、原名稱、新位置),可還原、可續跑。
3. **刪除只丟資源回收筒**(Graph `DELETE`);不永久刪除、不清空回收筒/垃圾桶,除非使用者主動要求。
4. **受保護項目一律不碰**;文件與專案類(程式碼、文件、設定)即使內容相同也不自動刪。
5. **平行優先**:獨立工作先平行(4 路起跳,遇 429/503 降),寫入同一目的地的序列化;遵守 `Retry-After`。長任務見 `user-preferences.md`「長時間任務」。
6. **token** 不印出、不進 repo、不上傳、權限 600、不主動刪(見 `references/user-preferences.md`)。
7. 預覽裡的「估計」要標依據與信心;不確定的列給使用者,不要硬放。

## 標準匯入/整理流程(10 步)
0. **查已做過的**:用 delta 快照與紀錄比對,避免重工。
1. **delta 快照**:Graph `/drive/root/delta` 全量一次,之後用 deltaLink 增量;背景跑,寫 `_new` 再換成基準並留 `_old`。含雜湊(sha1/sha256/quickXor,約 97% 有)。快照有少量沒有 `name` 的「幽靈項目」(實查 404),略過;完整路徑靠 `parentReference.id` 鏈重建(快照路徑以 `/root/...` 開頭)。大量編輯與 delta 同時進行會讓快照落後,大批操作後要再刷新。
2. **盤點**:每個資料夾的檔數、大小、副檔名分布。
3. **壞檔篩查**:0 byte、副檔名與實際格式不符(看檔頭位元組,不改檔名)、上傳中斷殘檔(大小不一致)。
4. **內容驗證式分類**:看內容(縮圖/檔頭/EXIF/內文)而非資料夾名或副檔名;無法判斷列「待使用者決定」。
5. **去重**:身分鍵 = (大小, sha1 或 quickXor),只刪完全相同內容。比資料夾是否重複用**逐檔雜湊**,不比總大小。保留優先序:路徑較「正式」的分類 > 檔名較有意義 > 時間較早。
6. **照片/影片檔名重編**:以內部拍攝時間為準,合理性檢查見 `user-preferences.md`「照片、影片的時間」。
7. **時間校正**:PATCH `fileSystemInfo` 必須同送 `createdDateTime` 與 `lastModifiedDateTime`;改名、搬移也送原值保留時間。`photo.takenDateTime` 的時區處理見 `user-preferences.md`「OneDrive 批次改時間」。
8. **分類搬移**:搬前先查目的地同名;資料夾同名 → 遞迴合併。
9. **帳號對照表更新**:哪些來源帳號已搬完、可保留或停用,由使用者決定。
10. **紀錄**:預覽 CSV 與執行紀錄 CSV 都上傳到雲端的紀錄資料夾(檔名加日期後綴)。

## 遞迴合併(同名資料夾)
- 同名資料夾 → 遞迴進去;同名檔且雜湊相同 → 來源丟回收筒;同名但內容不同 → 不覆蓋,放進碰撞子資料夾 `來自<來源>_重名_*`。
- 來源資料夾**驗證為空**(每一層、含空子資料夾)才刪。
- 用 PATCH `parentReference`(必要時加 `name`)並帶 `@microsoft.graph.conflictBehavior: fail`;失敗不重試覆蓋。
- 同目的地的工作序列,互不相干的組別平行(4 執行緒)。

## 同名不同內容檔的改名後綴
日期來源優先序:EXIF > 檔名內的日期或 epoch(視為 UTC+8,標「時區未驗證」)> 合理的雲端建立時間(排除匯入當天)> 都沒有 → 以所在資料夾名當前綴(`<資料夾名>_<原檔名>`)或固定後綴 `_來自<來源>`。改完放回原父資料夾,輸出「改前/改後」對照表;已有日期後綴的不重複疊加。

## 人物/人名資料夾的跨庫合併
配對用**名稱前綴**(一邊可能多了真名或「資料夾」字樣),不要只比完全相同名稱;只有弱匹配(單一字串近似)時列給使用者確認,不自行猜是同一人,也無法以臉辨識。確認後才合併,走上面的遞迴規則。

## 殘留資料夾(例如 NAS 匯入殘留)併入既有分類
逐一對照既有分類樹,有明確對應就併,沒有就列清單給使用者;最後驗證殘留資料夾為空才刪。

## 限流與穩定
429:4–6 路平行、每路約 6 執行緒(約每秒 25 筆);遵守 `Retry-After`,不把可能等很久的重試串在後面還有工作的流程;同時多個掃描會互相拖慢。Graph 是唯一準則,連接器上傳有 1 MB 限制,大檔走本機同步(見 `references/user-preferences.md`)。

## Google Drive
見 `user-preferences.md`「Google Drive」與 `media-tools/gdrive_*.py`:先看 `ownedByMe`;搬前查同名;清垃圾桶是非同步、輪詢到 0 筆;刪來源前用 md5 或下載回來比對目的地副本。

## 參考
- `references/onedrive-graph-recipes.md`:Graph API 端點、請求包裝、`python3 -I` 陷阱
- `references/user-preferences.md`:使用者偏好唯一來源(動手前先看)
- `references/lessons-learned.md`:教訓清單
- `assets/import-checklist.md`:新檔案匯入檢查清單

## 維護(重要)
- 本技能是使用者偏好的唯一來源;偏好變更改這裡,不改根目錄 `CLAUDE.md`。
- **每次變更本技能後,回報時提醒使用者「需合併分支才會生效」**,並說明審查登記會變 STALE(不自行 `--mark`)。
