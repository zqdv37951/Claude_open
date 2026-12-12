# 使用者偏好

## 壓縮照片或影片時,保留原檔的時間

- 壓縮後的成品,**修改時間和建立時間要和未壓縮的原檔相同**。
- 使用者雲端(OneDrive)裡已經壓過的影片也一樣:壓縮檔的時間要和未壓縮的原檔一致。
- 做壓縮、轉檔、重新編碼之前,先記下原檔的時間;做完之後,先核對成品的時間,再回報完成。

### 做法備忘

| 要保留的 | 做法 |
|---|---|
| 影片容器內的拍攝時間(`creation_time` 等) | `ffmpeg -i 原檔 ... -map_metadata 0 成品` |
| 照片 EXIF | `exiftool -TagsFromFile 原檔 -all:all 成品` |
| 修改時間(Linux、macOS) | `touch -r 原檔 成品` |
| 建立時間(Windows) | PowerShell:`(Get-Item 成品).CreationTime = (Get-Item 原檔).CreationTime`,修改時間用 `LastWriteTime` 同樣處理 |

### 限制(已確認)

- Microsoft 365 連接器的 OneDrive 工具沒有設定建立或修改時間的參數,單檔上限約 1 MB,影片無法透過它上傳或修時間。
- 所以時間要在**本機**設定好,再讓 OneDrive 同步用戶端上傳。同步後雲端是否保留這些時間,要到雲端核對,不能假設。
- 轉檔、剪輯和重新上傳常常會洗掉拍攝日期,所以壓縮後一定要檢查。
