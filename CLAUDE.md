# 專案筆記

這個 repo 是公開的,**只放需要 deploy 的網頁**(`web-tools/`、`travel-itineraries/`)。

技能(`drive-organize`、`cheap-flights`、`travel-plan-aston`、`skill-inspector`)、`media-tools/`、筆記與使用者偏好都已搬到私人 repo `zqdv37951/Claude_private`,不要再放回這裡。

## 登入憑證(token)不要沒事就刪

OneDrive、Google Drive 等登入 token 檔(含快取),不要在工作做完後主動刪除;只有使用者明確要求刪,或確定已外洩,才刪。不印出內容、不寫進 repo(repo 是公開的)、不上傳到雲端,權限 600。

使用者上傳的 cookie 檔,以及我用 cookie 建立的登入設定／登入階段(例如 BaiduPCS-Go 的 login),同樣沒有使用者明確同意,不要刪、不要 `shred`、不要自己登出;用完只告訴使用者它們還在哪裡。「做完會刪掉」的預告不算同意。

使用者要 OneDrive 的 token 時,一律同時取得讀和寫(`Files.ReadWrite`),不要只取讀。

## 整理雲端檔案前

整理或比對雲端檔案前,先讀 `Claude_private` 的 drive-organize 技能和 `Drive整理紀錄` 的最新快照。
