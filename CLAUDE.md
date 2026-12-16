# 使用者偏好

使用者偏好、雲端硬碟(OneDrive / Google Drive)經驗、拍攝時間、壓縮命名、長時間任務的完整規則,**以技能為準**:

- `.claude/skills/drive-organize/SKILL.md`(流程)
- `.claude/skills/drive-organize/references/user-preferences.md`(偏好細節)

碰到上述主題(批次處理檔案、壓縮照片影片、整理雲端、長時間任務)先讀技能,不要在這裡重複寫規則。

## 平行處理

批次、多檔案、彼此獨立的工作先嘗試平行(4 路起跳,遇 429/503 或登入失效再降);確定不行(有相依、會互相覆寫、受限於速率或登入)才改循序並簡短說明原因。細節見技能。

## 維護規則

- 偏好有變更時,**改技能檔,不改這裡**。
- 技能檔每次有變更(新增、修改、刪除),**回報時要提醒使用者:變更在分支上,需要合併到 main 才會生效**(分支 `claude/drive-organize-skill`,除非使用者要求,不自行開 PR)。
- 技能一改,`.claude/skill-reviews.json` 的審查會變 STALE;回報時一併說明,不自行 `--mark`。

## 登入憑證(token)不要沒事就刪

OneDrive、Google Drive 等登入 token 檔(含快取),**不要在工作做完後主動刪除或銷毀**;只有使用者明確要求刪,或確定已外洩,才刪。仍要保護:不印出內容、不寫進 repo(repo 是公開的)、不上傳到雲端,權限 600。
