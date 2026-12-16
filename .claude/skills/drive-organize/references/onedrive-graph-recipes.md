# OneDrive Graph API 要點(泛稱與偽程式碼)

基底:`https://graph.microsoft.com/v1.0/me/drive`

| 動作 | 呼叫 |
|---|---|
| 依路徑取項目 | `GET /root:/<路徑>` |
| 列子項目(分頁) | `GET /items/{id}/children`,跟著 `@odata.nextLink` |
| 搬移 / 改名 | `PATCH /items/{id}`,body 含 `parentReference: {id: <新父id>}` 和/或 `name` |
| 刪除(進回收筒) | `DELETE /items/{id}` |
| 上傳小檔 | `PUT /items/{folder-id}:/{name}:/content` |
| 建資料夾 | `POST /items/{id}/children`,body `{name, folder: {}, "@microsoft.graph.conflictBehavior": "fail"}` |
| 改時間 | `PATCH /items/{id}`,`fileSystemInfo: {createdDateTime, lastModifiedDateTime}` **兩個都送** |
| 全量/增量快照 | `GET /root/delta`,之後用 `@odata.deltaLink` |

## 搬移/改名時保留時間
```
PATCH /items/{id}
{ "parentReference": {"id": "<dest-id>"},
  "name": "<新名>",                      # 不改名可省
  "@microsoft.graph.conflictBehavior": "fail",
  "fileSystemInfo": {"createdDateTime": <原值>, "lastModifiedDateTime": <原值>} }
```
套用後讀回比對名稱、父資料夾、時間。

## 請求包裝(偽程式碼)
```
def call(method, url, **kw):
    for attempt in range(6):
        r = http(method, url, headers=auth(), **kw)
        if r.status == 401: refresh_token(); continue
        if r.status in (429, 503, 502, 504):
            sleep(Retry-After or backoff(attempt)); continue
        return r
```
- token 檔放 scratchpad 或 `~/.cache`,權限 600,絕不進 repo、不印出。登入用 `media-tools/onedrive_login.py`。
- 不要把可能等很久的 `Retry-After` 串在後面還有工作的流程。

## 陷阱
- **`python3 -I`**(isolated 模式)不含腳本目錄,自寫的 `import 共用模組` 會失敗。只在讀取不可信資料、且不需 import 本地模組的腳本才用 `-I`。
- delta 快照可能含沒有 `name` 的幽靈項目(實查 404),略過。
- 只送建立時間會讓修改時間被重設(見 `user-preferences.md`)。
- OneDrive 雜湊有時只有 quickXor、沒有 sha1:驗證內容改下載回來比 md5。
