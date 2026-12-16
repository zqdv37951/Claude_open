# 使用者偏好(本技能是唯一來源)

> 這份是使用者偏好的**唯一來源**(原 `CLAUDE.md` 的內容已移到這裡)。要改偏好就改這裡,不要改 `CLAUDE.md`。每次變更要提醒使用者合併分支。

## 平行處理
批次、多檔案、彼此獨立的工作(下載、轉檔、上傳、掃描、查詢)先嘗試平行;確定不行(有相依、會互相覆寫、受限於速率或登入)才改循序,並簡短說明原因。切成互不重疊的幾份(`--shard k/n`),各寫自己的紀錄檔,已完成的跳過、失敗的可重跑。平行度從 4 左右開始,遇到 429/503 或登入失效再降。

## 照片、影片的時間
- 以**檔案內部拍攝時間**為主(影片 `creation_time`、Apple `creationdate`,照片 EXIF);壓縮成品要與原檔相同。
- 拍攝時間要合理:不得是 1904/1969/1970 空值或紀元殘值、不得比現在晚、不得是壓縮或搬移當天、不得偏離附近檔案(同資料夾、檔名日期或編號相近)太遠;偏太遠不要沿用,列給使用者決定。
- 檔案修改/建立時間只是輔助,盡量一致,不必反覆修,也不因它不一致而阻擋完成。
- 壓縮、轉檔前先記下原檔的內部拍攝時間與檔案時間;完成後先核對內部拍攝時間(必要),再看檔案時間(盡量),才回報完成。

| 要保留的 | 做法 |
|---|---|
| 影片容器拍攝時間 | `ffmpeg -i 原檔 ... -map_metadata 0 成品` |
| 照片 EXIF | `exiftool -TagsFromFile 原檔 -all:all 成品` |
| 修改時間(Linux/macOS) | `touch -r 原檔 成品` |
| 建立/修改時間(Windows) | PowerShell 設 `CreationTime`、`LastWriteTime` |

限制:Microsoft 365 連接器的 OneDrive 工具不能設時間、單檔約 1 MB,影片不能經它上傳。時間要在本機設好再讓同步用戶端上傳,同步後要到雲端核對。補回內部拍攝時間用 `media-tools/onedrive_restore_container_time.py`。

## OneDrive 批次改時間
- PATCH `fileSystemInfo` 一定要同送 `createdDateTime` 與 `lastModifiedDateTime`(修改時間送原值)。
- 照片 `photo.takenDateTime` 是「當地時間被當 UTC」:用它和修改時間的差(整數小時、誤差 2 分鐘內)推時區;無法比對才假設 UTC+8,清單標「時區未驗證」。影片 `mvhd`、Apple `creationdate` 不用校正。
- 批次寫入前先預覽、使用者同意再套用;寫前存「改前時間」備份 CSV,寫完逐筆讀回,最後重新列出雲端獨立核對。
- 限流:4–6 路平行、每路約 6 執行緒(約每秒 25 筆);遵守 `Retry-After`,不把可能等很久的重試串在後面還有工作的流程。
- 沒有拍攝日資料的檔案(截圖、下載檔等)不硬補;檔名日期與內部時間差太多的列給使用者。
- 工具:`onedrive_scan_internal_times.py`、`onedrive_ledger.py`、`onedrive_set_created.py`(快速模式用 id)、`onedrive_restore_container_time.py`、`onedrive_dup_report.py`、`onedrive_write_exif.py`。

## Google Drive
- 工具:`gdrive_scan.py`(唯讀)、`gdrive_move.py`(預設預覽,`--apply` 才搬,搬前備份原父資料夾、搬後讀回)、`gdrive_to_onedrive.py`(不刪來源)。授權用環境變數 `GOOGLE_API` 與 token 檔。
- 先看 `ownedByMe`:False 的是別人分享的,不占額度、多半搬不動刪不了。`about.storageQuota` 的 `usageInDrive`、`usageInDriveTrash` 才是 Drive 本身用量。
- 搬到目的地前先查同名(Drive 允許同名資料夾並存),有就併進去。
- 清空垃圾桶是非同步,要輪詢到 0 筆;清空前存清單(id、名稱、大小、md5)並放雲端留底;清空是永久刪除,要另外同意。用「丟垃圾桶」而非永久刪除。
- 刪來源前先用 md5 或下載回來比對目的地副本。
- OneDrive 有時只有 quickXor、沒有 sha1:驗證內容改下載回來比 md5。
- 上傳中斷會留 0 byte 殘檔:重跑要比大小,不同就覆蓋。
- 副檔名與實際格式不符時不改檔名;`onedrive_write_exif.py` 看檔頭判斷真實格式。
- `photo.takenDateTime` 寫入 EXIF 後會延遲更新:用本機 exiftool 讀回或晚點再查。

## 長時間任務
1. 預計超過幾分鐘的工作用 `setsid nohup <腳本> > /dev/null 2>&1 < /dev/null &` 脫離 session(普通 `nohup &` 會在 session 重載時被終止)。
2. 外面包自動重啟迴圈(每路最多重啟約 6 次),靠紀錄檔跳過已完成。
3. 可續跑 + 平行(`--shard k/n`),每筆結果即時寫紀錄;已知「核對未過」的續跑時不重做,留給人工。
4. 用 `create_trigger` 建每小時的 cron(綁定目前 session)做「長時間任務每小時檢查」,目的是讓 session 不閒置、順便看進度、掛了就接著跑;每次觸發都要實際檢查並簡短回報;全部完成後才用 `update_trigger` 停用。
5. 讓使用者看得到「正在跑」:程序放背景,自己用前景指令輪詢(單次約 9 分鐘,上限 10 分鐘),結束時印出進度(完成數、容量變化、失敗數)。
6. 另開 `run_in_background` 指令等程序結束(`ps aux | grep -E "[x]xx"` 中括號寫法);背景指令最長 2 小時;不要用 `sleep` 反覆輪詢。
7. 中斷後先檢查有沒有壞(0 byte、大小與紀錄一致、編碼與時長、檔尾可解碼、「雲端有、紀錄沒有」)。工具要設計成「壓完、核對通過才上傳」。
8. 容器閒置會被回收:重要結果上傳雲端或 commit。

## 壓縮對照表與命名
- 每次批次壓縮輸出對照表 CSV(至少 `原檔名`、`新檔名`;建議加路徑、大小、壓縮日期、原檔修改/建立時間),與成品放一起保管。
- 命名:`<原檔主檔名>_h265.<副檔名>`(例 `IMG_0155.MOV` → `IMG_0155_h265.mp4`)。後綴固定,CRF、解析度、preset 寫進對照表不寫進檔名;重壓沿用同名覆蓋;副檔名只在容器改變時才換;原檔主檔名一字不改(含結尾底線或空白,`CIMG2498_.mp4` → `CIMG2498__h265.mp4`)。
- 原檔暫不刪時,對照表狀態欄寫清楚;刪原檔前先確認壓縮檔時間已與原檔一致。
- 修雲端時間:`media-tools/onedrive_fix_times.py --manifest 對照表.csv`;沒有對照表才靠檔名規則猜,猜不到的列在「略過」。新命名方式要先加進 `sync_times.py` 的 `DEFAULT_STRIP`,否則靠對照表。
- 改名會更新雲端修改時間:順序是改名 → 更新對照表(另存新檔,留舊檔)→ 再跑 `--manifest` 修時間 → 預覽確認。

## 登入憑證
OneDrive、Google Drive 等 token 檔(含快取)**不要在工作做完後主動刪除**;只有使用者明確要求或確定外洩才刪。仍要保護:不印出、不寫進 repo(公開)、不上傳雲端,權限 600,放 scratchpad 或 `~/.cache`。容器被回收時 token 消失屬環境限制,再請使用者重新授權。
