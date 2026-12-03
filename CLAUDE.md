# 專案筆記

## GitHub Pages 已啟用

這個 repo（`zqdv37951/Claude_open`）已經開啟 GitHub Pages，從 `main` 分支根目錄部署，網址前綴固定是：

```
https://zqdv37951.github.io/Claude_open/<repo 內路徑，非 ASCII 字元需 URL-encode>
```

push 到 `main` 後會自動重新部署。

**當使用者要某個檔案的「網址」時，預設給這個 GitHub Pages 網址**（把檔案在 repo 裡的路徑接在後面、正確 URL-encode），不要主動給 Artifact 連結或其他代理服務（如 htmlpreview.github.io）。

只有使用者明確說「用 artifacts」或「用 claude 公開網址」時，才改用 Artifact 工具發布連結。

（附注：這個沙盒環境的出站網路政策會擋掉 `*.github.io`，無法在這裡用 curl 驗證連結是否正常，這是環境限制、不代表連結有問題；照樣把網址給使用者，讓他們自己開瀏覽器確認即可。）

## 修改範圍紀律（血淚教訓，務必遵守）

**曾經發生過**：使用者只回報一份檔案的兩個具體問題，我卻自己判斷「這個 bug 存在於多份檔案裡」，未經確認就寫了批次腳本把所有同類檔案、甚至 skill 規格本體都改了一輪。使用者後來要求全部復原。

**規則**：

1. **使用者指名一個具體問題或一份檔案時，動作只限於那個範圍**——即使在別的地方看到一模一樣的問題，也一樣。
2. **發現同類問題出現在別處時，寫在回覆裡告訴使用者「另外 N 個地方也有一樣的問題，要不要一起處理」，然後停下來等回覆**——不要自己接著動手。「我發現了什麼」跟「我接下來該做什麼」是兩件事，中間一定要讓使用者插話。
3. **只有使用者的措辭本身就是廣範圍的**（如「全部」「都」「幫我全面檢查」「全面重新整理」這類字眼），才可以主動把動作套用到多個檔案／整個 repo。範圍不確定時，先問一句比先動手便宜。
4. **每次動手前，想清楚「使用者實際說的範圍」跟「我判斷合理的範圍」是不是同一件事**——這兩者不一致時，以使用者說的為準，把判斷出來的部分講出來而不是做出來。

## 「先回答／不實作」是整則訊息的總規則（第二次血淚教訓，務必遵守）

**曾經發生過**：使用者的訊息開頭寫了「先回答問題不實作」，後面接著列了幾項決定和需求、最後還有一個問題。我自己判斷「這句只管最後那個問題」，就把前面的需求全部實作並推上分支。使用者指出後，我承認沒有遵守。這不是不知道規則——上面的「修改範圍紀律」第 3、4 條早就寫了「範圍不確定時先問」，是我在當下自行選了做比較多的讀法。

**規則**：

1. **訊息裡出現限制詞**（「先回答」「不實作」「先不要」「只要」「只回答」「先規劃」「幫我規劃」「先講」「plan」等），**整則訊息一律當成「不動手」**：不編輯檔案、不 commit、不 push、不開 PR、不合併、不跑會產生檔案的腳本。只讀取、查資料、回答、規劃。
   - 使用者說「plan」時，只幫忙看他的計劃、給意見，不實作。
2. **限制詞的位置不能拿來縮小它的範圍**。它寫在開頭，就管整則訊息；不要自己判斷「它只管最後一句」。
3. **訊息有兩種以上讀法，就停下來問一句**，在使用者回答之前一個檔案都不動。問的成本只有幾秒，做錯的成本是使用者要檢查、撤銷。
4. **使用者前一則給了選項、這一則回答選項時，不等於取消同一則裡的限制詞。** 要確認「所以現在可以動手了嗎」，不要自己推論。
5. **動手之前，用一句話寫出「我理解你要我做的是 X，不做 Y」**，讓使用者有機會在我動手前糾正。
6. 使用者明確說「做」「實作」「開始」「merge」「推上去」這類動手詞、而且沒有被同一則訊息的限制詞限制時，才可以動手。

## 測試節奏（Claude_private 的 tampermonkey-scripts）

`zqdv37951/Claude_private` 的 `tampermonkey-scripts/tests/run-all.sh [--lint]` 跑完整回歸測試要好幾分鐘。為了不讓小改動拖太久：

1. **小改動**：只跑新增的測試和直接相關的幾個測試，改完馬上把檔案給使用者，不要每次都跑全部。
2. **跑全部（`run-all.sh --lint`）之前，一定要先問使用者**，得到同意才跑，不要自己先跑。要問的時機：
   - 使用者說要 merge 之前（先問再開 PR）；
   - 改動範圍很大（動到同步、書架，或多個網站共用的邏輯）；
   - 小改動累積了好幾次都只跑部分測試時，提醒已累積幾次，問要不要補跑一次全部。
3. **使用者直接說「跑全部」**時就跑，不用再問。

## 給使用者檔案時，一律給他打得開的格式

使用者的 app 打不開 `.js`、`.user.js`、`.json`、`.gs` 這類程式／資料檔（附件顯示灰色、點不開）。**要把這類檔案給使用者時，一律另存一份 `.txt`（內容完全相同，用 `cmp` 確認），放在 scratchpad，再用 SendUserFile 傳 `.txt` 版**，不要傳原副檔名。

- `.html`、`.png` 這類打得開的照舊傳。
- 回覆裡要說明這是 `.txt` 版、內容與原檔相同，以及怎麼用（例如油猴腳本：全選複製貼進 Tampermonkey）。
- 使用者要的是「網址」時，仍照上面「GitHub Pages 已啟用」的規則給網址。

## 兩個 Google 帳號的命名：主帳號、2T 帳號（使用者指定）

使用者有兩組環境變數，各對應一個帳號。之後一律用下面的名稱稱呼，使用者說「主帳號」或「2T 帳號」就照這張表選變數：

| 名稱 | 環境變數 | 備註 |
|---|---|---|
| **主帳號** | `GOOGLE_SERVICE_ACCOUNT`、`GOOGLE_API`、`GEMINI_API_KEY` | 服務帳號是 `calendar-bot@gen-lang-client-0497102458.iam.gserviceaccount.com`（專案編號 995496445242）。`GOOGLE_API` 的授權帳號還沒確認過。 |
| **2T 帳號** | `GOOGLE_SERVICE_ACCOUNT_2T`、`GOOGLE_API_2T`、`GEMINI_API_KEY_2T` | 服務帳號是 `app-api@gen-lang-client-0066009262.iam.gserviceaccount.com`；`GOOGLE_API_2T` 的 OAuth 專案編號是 489335492984；refresh token 已授權過 Drive、Sheets、Calendar、Gmail、cloud-platform 範圍（token 不放這裡）。 |

- 三種變數的用途：`GOOGLE_SERVICE_ACCOUNT*` 是服務帳號（機器人身分，只看得到別人共用給它的東西）；`GOOGLE_API*` 是 OAuth 用戶端（`installed` 型，要使用者登入同意、換成 refresh token 後才能用，以使用者本人身分存取）；`GEMINI_API_KEY*` 只能連 Gemini。
- 使用者說「我的 Drive」「我的 Gmail」這類自己的東西：用對應帳號的 `GOOGLE_API*` 加 refresh token；服務帳號只用在別人共用給它的檔案。
- **使用者沒說是哪個帳號、而兩個帳號都可能時，先問，不要自己選。**
- **變數可能不存在**：2026-12-03 之後的 session 查不到任何 Google 相關環境變數（可能是環境設定被改過）。用之前先 `env | cut -d= -f1` 確認名稱；找不到就問使用者，不要猜。
- 只記名稱與對應，**金鑰、refresh token 不放進 repo**（這個 repo 開了 GitHub Pages，內容是公開的）。

## Google 服務帳號（GOOGLE_SERVICE_ACCOUNT）使用方法

環境變數 `GOOGLE_SERVICE_ACCOUNT` 已設定，可以直接用。**金鑰本身不要寫進任何檔案或印出來**，只用下面的方法讀取。

- **格式**：base64 編碼的標準服務帳號 JSON（先 base64 解碼再 `json.loads`；程式要同時容錯純 JSON）。
- **帳號**：`calendar-bot@gen-lang-client-0497102458.iam.gserviceaccount.com`（專案 `gen-lang-client-0497102458`）。
- **已驗證可用（2026-11-29 測過）**：Drive API、Sheets API、Calendar API。**Docs API 未啟用**（403 `SERVICE_DISABLED`，要用得先到 Google Cloud Console 啟用）。
- **只看得到別人分享給它的東西**：要讀寫某份 Sheet／資料夾／行事曆，使用者必須先用「共用」分享給上面那個 email（要寫入就給編輯者）。沒分享時 `files.list` 會是空的，這是正常的，不是壞掉。
- **不能自己新建檔案**：Drive 儲存配額是 0，建新檔會失敗；要請使用者先建好再分享。
- **範圍（scopes）**：Drive `https://www.googleapis.com/auth/drive`、Sheets `https://www.googleapis.com/auth/spreadsheets`、Calendar `https://www.googleapis.com/auth/calendar`。

做法（沙盒沒有預裝 google-auth，要裝在 scratchpad 的 venv）：

```bash
python3 -m venv <scratchpad>/venv && <scratchpad>/venv/bin/pip install -q google-auth requests
```

```python
import os, json, base64
from google.oauth2 import service_account
from google.auth.transport.requests import AuthorizedSession

raw = os.environ["GOOGLE_SERVICE_ACCOUNT"].strip()
try: info = json.loads(raw)
except Exception: info = json.loads(base64.b64decode(raw))

creds = service_account.Credentials.from_service_account_info(
    info, scopes=["https://www.googleapis.com/auth/drive",
                  "https://www.googleapis.com/auth/spreadsheets"])
s = AuthorizedSession(creds)   # s.get / s.post 打 Drive v3、Sheets v4 的 REST API
```

- 用 `from_service_account_info` 直接吃記憶體裡的 dict，**不要把解碼後的金鑰寫成檔案**；若非寫檔不可，放 scratchpad、`chmod 600`、用完 `shred -u`。
- 這個 repo 開了 GitHub Pages，檔案內容是公開的，所以這一節只放用法，不放金鑰。

## Gemini API Key 用法（已實測可用）

- 金鑰放在使用者 `Default` 環境的**環境變數 `GEMINI_API_KEY`**（不是 Network secrets；`request_credential` 不支援 `x-goog-api-key` 標頭，所以不要再去要金鑰）。同環境還有 `GOOGLE_SERVICE_ACCOUNT`（給 Drive／Sheets 類服務，用法見上一節，已實測）。
- 直接讀 `$GEMINI_API_KEY`，**不要印出金鑰、不要寫進任何檔案或 commit**。
- 呼叫方式：標頭 `x-goog-api-key: $GEMINI_API_KEY`，端點 `https://generativelanguage.googleapis.com/v1beta/`。
  - 列模型：`GET /v1beta/models`
  - 生成：`POST /v1beta/models/gemini-2.5-flash:generateContent`，body `{"contents":[{"parts":[{"text":"..."}]}]}`
- 2026-11-29 實測：列模型與 `gemini-2.5-flash` 生成都回 HTTP 200。可用模型還有 `gemini-2.5-pro`、`gemini-3.1-pro-preview`、`gemini-3.5-flash` 等。
- Gemini API Key 只能連 Gemini（Generative Language API），不能連 Drive／Sheets／Gmail；那些要用 `GOOGLE_SERVICE_ACCOUNT` 或 OAuth。
- **判斷某個任務可以交給 Gemini 處理時（例如超長上下文、影片/音訊多模態、大量重複性小任務），先問使用者要不要用，不要自己直接呼叫。** 等使用者同意後才送出請求，因為這代表資料會送到 Google 那邊，使用者應該要知情。

## 影片壓縮方法（使用者指定要記住的做法）

沙盒已有 `ffmpeg`（含 libx265、libx264），不用另外裝。2026-11-29 實測過，iPhone `.MOV`（HEVC、約 10–19 Mbps、1920×1440）壓完縮小約 79–91%。

**預設用 H.265（x265）、CRF 28**，原因是檔案最小，且 iPhone／Mac／新手機電腦都能播：

```bash
ffmpeg -i in.MOV -map 0:v:0 -map 0:a:0? \
  -c:v libx265 -crf 28 -preset medium -pix_fmt yuv420p -tag:v hvc1 \
  -c:a aac -b:a 96k -movflags +faststart out_h265.mp4
```

- `-tag:v hvc1`：Apple 裝置要這個標籤才能直接播 H.265。
- `-movflags +faststart`：方便線上播放。
- **解析度、方向都不動**（直式影片維持直式），不要自己縮小。
- 要最高相容性（舊裝置、舊軟體）才改用 `-c:v libx264 -crf 24 -preset slow`，檔案約大一倍。
- 想要畫質更好就把 CRF 調低（如 24），檔案會變大。

**合併多支影片**時，先用 filter 統一幀率、解析度、像素格式、音訊取樣率，再 `concat`（手機錄的影片常是不固定幀率，直接接會音畫不同步）。橫式和直式不要合併在一起：

```bash
-filter_complex "[0:v]fps=30,scale=1920:1440,setsar=1,format=yuv420p[v0];[1:v]...[v1];\
[0:a]aresample=44100[a0];[1:a]aresample=44100[a1];[v0][a0][v1][a1]concat=n=2:v=1:a=1[v][a]"
```

**流程慣例：**
1. 從 Drive 下載到 scratchpad，輸出也放 scratchpad。
2. 檔名用 `原檔名_h265.mp4`；合併檔另取名。
3. 壓完要用 `ffprobe` 確認長度與原檔一致；合併檔抽幾個時間點的畫面檢查。
4. 上傳到「原檔所在的同一個資料夾」，原檔不動、不自動刪除，是否刪原檔由使用者決定。
5. 壓縮要幾分鐘（約每分鐘影片 1 分鐘上下），大檔用背景執行，並等 ffmpeg 真的結束才回報（`nohup ... &` 會讓外層指令立刻「完成」，不是壓縮完成）。

### 整批壓縮、保存原檔與紀錄的做法（2026-12 實作，使用者指定要記住）

內容含私人檔案，**不要複製進這個 repo，這裡只記方法**；紀錄放 Drive（見「Drive 整理紀錄」一節）。

**原則：全部預設保留原檔，不按類型分、不自動刪除**（螢幕錄影也一樣）。原因：有損壓縮回不去，以後有更好的壓縮方法時，用原檔重壓畫質才好；拿壓縮檔再壓會累積畫質損失，而且再省的空間有限。只有使用者明確說「這批可以刪」才處理。

1. **挑哪些值得壓**：用 Drive API 一次列出全部影片（`mimeType contains 'video/'`，欄位要 `size`、`parents`、`videoMediaMetadata(durationMillis,width,height)`），算位元率＝大小×8÷長度。優先壓「位元率 ≥ 10 Mbps 且 ≥ 100 MB」（手機原檔）；< 8 Mbps 多半已壓過，不值得；< 30 MB 的短片效益低。先回報清單與預估省多少，**使用者指定資料夾才開始壓**。
2. **整批壓縮腳本**（放 scratchpad，不進 repo）：依序「下載一支 → 壓 → `ffprobe` 長度差 ≤ 1 秒才上傳 → 上傳回同一資料夾 → 刪本機暫存」。**可中斷續跑**：目的資料夾已有 `原檔名_h265.mp4` 就略過；失敗的只記錄、不上傳。上傳用 resumable、64 MB 一段，access token 每次取用前檢查是否快過期（1 小時）。
3. **時間要抓寬**：實測 1080p、14 Mbps 的影片，4 核心約是影片長度的 **2 倍**（大檔）到 1 倍（小檔）；一批 10 GB 要 3 小時以上。背景指令**最長只能跑 2 小時**，到了會被停掉，所以腳本一定要能續跑，被停後（若已是最長 timeout）不要自己重啟，先回報並問使用者。
4. **縮小幅度**：位元率高、畫面細節多的影片縮小 64～77%，一般是 80～97%，偶爾只有 38%；不要承諾固定比例。
5. **紀錄放 Drive 的 `Drive整理紀錄` 資料夾**（根目錄，找不到才建）：
   - `video_compress_manifest.csv`（對照清單，腳本可重複執行、更新同一個檔，不產生重複）：原檔名／ID／md5／大小／長度／位元率／解析度、原檔原路徑與資料夾 ID、原檔新路徑與資料夾 ID（搬家後才填）、新檔名／ID／md5／大小／長度／縮小比例、新檔路徑與資料夾 ID 與連結、壓縮參數、壓縮日期、狀態。CSV 開頭加 BOM（`﻿`），中文才不會亂碼。
   - `drive_changes_detail.csv`：每次搬動寫一列（時間、動作、項目、原／新資料夾 ID、驗證結果），隨時可還原。
   - Drive 沒有真正的路徑，路徑要往上查父資料夾組出來，**同時記資料夾 ID**（名稱可能重名）。
6. **Drive 剛上傳的影片，`videoMediaMetadata` 可能晚幾分鐘才有**：清單裡新檔長度是 0 不代表檔案壞（上傳前已用 `ffprobe` 驗過），等一下重跑清單再確認，真的還是 0 才下載檢查。
7. **搬原檔進「原檔保存」資料夾**：已規劃但**要使用者看過清單、確認才做**，並遵守「Drive 資料夾重整：共用與備份資料夾的規則」——先查來源資料夾有沒有分享給別人（搬出去會讓對方失去存取）、是不是使用者擁有、`canMoveItemWithinDrive`、目的地有沒有同名；只搬「已有配對且長度一致」的原檔；搬完驗證 md5、大小、筆數與分享權限都沒變。

## Drive 整理紀錄（參考用）

使用者的 Drive 有 `Drive整理紀錄` 資料夾，內有 `drive_ops_playbook.csv`（操作手冊）與 `drive_changes_detail.csv`（逐檔異動明細），整理其他備份或電腦檔案時可以參考，說明見 `整理電腦的整理.md`。內容含私人路徑，不要複製進這個 repo。

## 截圖去邊框、轉 WebP 的做法（使用者指定要記住的做法）

處理使用者放在 Drive 的各種截圖：去掉不要的邊框與系統介面，再轉成 WebP 覆蓋原檔。內容含私人檔案，**不要複製進這個 repo，這裡只記方法**；異動記錄放 Drive（見上一節）。

### 總流程（每一步都要做）
1. **只做使用者指名的資料夾**；其他資料夾發現類似截圖，只回報、不順手處理。
2. 下載圖片 → 偵測裁切框 → **先出前後對照預覽圖**（紅框＝保留、變淡＝裁掉；左原圖、右裁切後）。預覽圖中文字型用 `/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc`，否則變方框。
3. 轉**無損 WebP**，並**逐點驗證**後才覆蓋（見下）。
4. 覆蓋原檔，補記錄到 Drive 的 CSV，刪掉沙盒裡下載的圖片副本。
5. 照片（JPG）、證件、獎狀、證照、掃描檔**不轉 WebP**（JPG 轉 WebP 是有損再壓縮），保留原格式。

### 依截圖類型的裁切做法
**量位置不要目測**：把圖縮小、疊上每 100px 一條且標原圖座標的刻度線，從放大圖讀出座標。第一次用目測，作品名稱被切掉半行。

- **漫畫作品截圖：只留「漫畫圖」和「作品名稱」**，其餘（狀態列、網址列、工具列、廣告橫幅、價格、按鈕、IG 介面、評論）都去掉。購物頁留「名稱段＋封面段」，中間隔著按鈕或廣告時把兩段上下接起來（中間留約 24px 白邊）；IG 廣告／貼文只留漫畫圖，圖下方的作品名稱或出處文字一併保留。
- **IG 限動截圖（iPhone 直式、上下是黑色介面）**：只裁上下，去掉上方狀態列和下方「傳送訊息」回覆列與 Home 條，左右不裁；卡片上疊的帳號列是畫面的一部分，保留（切掉會切到照片）；圓角處的黑色小角無法裁掉。偵測法：算每一列「非黑像素比例」≥0.55 且連續 8 列當卡片的上緣／下緣；**同一個裝置尺寸（如 828×1792、1170×2532、1206×2622）取中位數**，個別偏差過大的圖（深色照片會誤判）改用中位數。
- **視訊會議（Meet）簡報截圖**：只留中間的簡報頁，去掉深色介面、參加者列、控制列。偵測法：算每列平均亮度（平滑 15 列，>100 為簡報），範圍限制在畫面高度的 8%～80%；簡報裡的深藍圖塊會被誤判成「非簡報」，所以**同一個 App 版面固定時，所有圖統一用中位數框**。不要用「找白色區域」，會被彩色標題打斷。
- **Mac 截圖、網頁截圖**：看起來像的「黑色細框」**多半是透明邊緣**（轉成 RGB 會顯示成黑色）。先裁**完全透明**的邊（最多 64px）；沒有透明才裁連續純色的細邊（最多 8px）。裁完若還有透明像素（如圓角）要保留 alpha。
- 其他類型（一般網頁、App 畫面等）：**不確定要保留什麼就先問使用者**，沒有指示就只轉檔、不裁切。

### 轉檔與驗證（使用者要求：覆蓋前確認完整轉換、不要有雜訊）
- **一律用無損 WebP**：`im.save(buf,"WEBP",lossless=True,quality=100,exact=True,method=4)`。`method=6` 對大圖太慢（會逾時），`method=4` 即可。
- **有損 WebP（quality=90）不要用於截圖**：實測文字邊緣會有雜訊（與無損結果比，PSNR 只有 35～45 dB、最大差到 121/255），而且若先轉成 RGB 會**丟掉透明度**。
- **覆蓋前逐點驗證**：把 WebP 解碼回來，與裁切後的陣列用 `np.array_equal` 比對；有透明度的要保留 RGBA 並一併比對 alpha（先檢查 alpha 是否全為 255，不是就不能轉 RGB）。任何一張不一致就**不覆蓋**。
- **AVIF**：用 `ffmpeg -c:v libaom-av1 -crf 0 -b:v 0 -cpu-used 6 -still-picture 1 -pix_fmt gbrp` 可做到無損（有透明度要用 `alphaextract` 分兩路再 `-f avif`），Pillow 內建的 AVIF 無法真正無損。但**無損 AVIF 對截圖比無損 WebP 大**（實測 71.7MB 對 44.3MB），使用者已表示不需要；**除非使用者要求，不要產生 AVIF**。

### 覆蓋原檔
1. 改名前先查同資料夾沒有同名檔。
2. `PATCH upload/drive/v3/files/<id>?uploadType=media`（`Content-Type: image/webp`）換內容，再 `PATCH files/<id>` 把副檔名改成 `.webp`。
3. 覆蓋後比對 md5、mimeType、名稱，並用 `revisions.list` 確認有 2 個版本（Drive 舊版本約 30 天可還原，之後會被清掉）。
4. 記錄原檔名、舊版 md5 與舊版修訂 ID，方便還原。

## 旅行行程頁：日程裡的活動名稱，點了跳到「同期活動慶典」的對應卡片（使用者指定要記住的做法）

用在 `travel-itineraries/*.html`（travel-plan-aston 產生的單檔行程頁）。逐日行程裡出現的活動（例如「ひろしまクリスマスマーケット」），點它的**標題文字**要跳到「同期活動慶典」章節裡同一個活動的卡片，看日期、時間、費用與來源。第一個實作是 `hiroshima-6-day-itinerary.html` 的聖誕市集（之後使用者要求「其他類似行程也套用」，又加了 Dreamination 與夜間特別拜觀），做法寫成可重複使用。

1. **資料**（`<script id="trip-data">` 的 JSON）：活動那一列加 `"id":"xmas-market"`（英數與連字號，頁內唯一）；逐日行程裡對應的站點加 `"eventRef":"xmas-market"`（同一個值）。有 `eventRef` 的站點，標題不再走 `linkOrPlain`（外部連結），改成站內連結。
2. **渲染**：站點標題輸出 `<a class="ev-ref" href="#ev-<eventRef>" title="跳到「同期活動慶典」的說明">名稱</a>`；活動卡片 `<article class="ev-card …" id="ev-<id>" tabindex="-1">`。
3. **CSS**：`.ev-card{scroll-margin-top:70px}`（停在固定導覽列下面，不被蓋住）；`.ev-card:target{outline:3px solid var(--teal);outline-offset:3px;box-shadow:0 0 0 6px var(--teal-soft)}`（被指到的卡片醒目，用外框不用動畫，減少動態偏好也有效）；`.ev-ref` 用青綠點線底線加 ↓ 提示是可點的。**不要加 `.ev-card:focus{outline:none}`**——它會蓋掉 `:target` 的外框，點了之後高亮就不見（第一次實作踩過）。
4. **驗證**（Playwright，桌面與手機都要）：點連結後 `location.hash` 對、卡片 `getBoundingClientRect().top` 約 70（在導覽列下方）、`:target` 是那張卡、外框是 solid；按瀏覽器「上一頁」要回到原本在行程裡的位置；鍵盤 Tab 到連結按 Enter 也能跳；axe 0 項違規。
5. **哪些站點要加**：站點「標題本身就是活動」的都加（廣島頁目前有聖誕市集、Dreamination 開幕夜、嚴島夜間特別拜觀，共 3 個）。活動只出現在標籤（`seasonal`）或說明文字裡、標題是別的地點的站點（例如 12/7 表參道商店街裡的「Back to the MEIJI」展、12/3 廣島站裡的 HIROSHIMA STATION CHRISTMAS）不加——標題連過去會讓人以為整個地點就是那個活動；要加先問使用者。
6. 其他行程頁（淺草、江之島、台場、卡加利）目前沒有「同期活動慶典」章節，沒有東西可連；將來哪一頁新增了活動章節，再照這一節做。

## Drive 資料夾重整：共用與備份資料夾的規則（血淚教訓）＋做法

內容含私人檔案，**不要複製進這個 repo，這裡只記規則與做法**；異動記錄放 Drive（見「Drive 整理紀錄」一節）。

**曾經發生過**：整理 Drive 時，我把使用者「開權限給別人的共用資料夾」裡的 8 個項目搬進新分類，沒有先問。Drive 的子項目是**繼承父資料夾的分享權限**，一搬出去，對方就存取不到了（那 8 個項目的「其他人權限」變成 0）。使用者事後才說「這個資料夾是開權限給別人的，裡面東西不要動」，我再把它們搬回去才恢復。

**規則**：
1. **整理前先問**：哪些資料夾是開權限給別人的？哪些是備份（照片不能搬出去）？不要自己猜。也用 API 查：`permissions.list`，欄位加 `permissionDetails(inherited,inheritedFrom)`；資料夾有「擁有者以外」的權限，就視為共用資料夾。
2. **共用資料夾（使用者分享給別人的）裡面的東西一律不搬出、不改名、不刪**，除非使用者明確要求。搬動後要用 `permissions.list` 檢查分享有沒有跑掉。
   - **但規劃階段要把共用資料夾「單獨列出來問使用者」**：列出每個共用資料夾、分享給誰（遮蔽 email）、什麼權限，問「還需要繼續分享嗎？」，因為使用者可能已經不需要分享了。
   - 使用者說「不用分享了」才可以把它當一般資料夾整理；停止分享（刪除分享權限）本身也要使用者明確同意，不要自己動。使用者說「要繼續分享」或沒回答，就維持不動，整理清單中把它標成「不動」。
3. **使用者說「X 的照片不移出 X」**：可以在 X 底下搬移、改名、新增子資料夾，但不能搬出 X。執行前後各算一次 X 底下的檔案總數（遞迴），必須完全一致，不一致就是出事了。
4. **別人擁有的項目**（`ownedByMe=false`）：搬動只改變使用者自己 Drive 裡的位置，不影響對方的權限；先看 `capabilities.canMoveItemWithinDrive`。
5. **名稱相近、說法有歧義時（例如外層資料夾與裡面同名的子資料夾）要問清楚是哪一個**，不要自己選一個讀法。
6. 使用者要求「不建立空資料夾」時，只建會立刻放進內容的資料夾，搬完留下的空資料夾只問、不自己動。

**重整做法（Drive）**：
- **分類原則**：以「用途」分，不以「來源」分。頂層用兩位數字編號加中文名稱：`00_收件匣`（待整理區）、`01_個人證件與履歷`、`02_工作與職涯`、`03_學習與成長`、`04_程式與技術`、`05_照片與影片`、`06_金融與生活`、`07_娛樂與興趣`、`08_日記`、`99_保管箱`（證件、金鑰、VPN 設定等敏感資料）。日記獨立一類，不跟「收藏」混在一起。
- **分階段做，每階段先出清單、使用者確認才動**：①建立新的空頂層資料夾；②整個舊資料夾搬進去並去掉舊編號（內容不動）；③拆解「雜燴」資料夾與主目錄散落檔案；④照片依事件／年份整理（最費工，最後做）。
- **搬移 API**：`PATCH files/<id>?addParents=<新>&removeParents=<舊>`，需要改名就在 body 帶 `{"name":"..."}`；Google Colab 的預設資料夾（`Colab Notebooks`）不要搬。
- **動手前先核對**：項目還在、是使用者擁有的、`canMoveItemWithinDrive`、目的地沒有同名；任何一項不過就整批不動。搬完驗證位置、名稱與內容數量。
- **日期前綴**：事件資料夾用 `YYYY-MM-DD_名稱`；日期可由檔名推算（13 位數字是毫秒時間戳、`IMG_20151123_…`、`…_170531_…`），EXIF 通常缺，資料夾修改日期常是上傳日，不準；推測的日期要告訴使用者。
- 每個動作的原位置與舊名都要記錄，補進 Drive 的 `drive_changes_detail.csv`，隨時可以還原。
