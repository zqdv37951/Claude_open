#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""列出 OneDrive 資料夾內檔案的「雲端時間」,並可和本機原檔比對。(唯讀,不下載、不修改雲端)

只用 Python 標準庫。直接問 Microsoft Graph 的 driveItem 欄位,所以影片也查得到。

雲端有兩組時間,意思不同:
  fileSystemInfo.createdDateTime / lastModifiedDateTime
      同步用戶端上傳時帶上來的「檔案本身的時間」(原本電腦上的建立/修改時間)。
      CLAUDE.md 要比對的就是這一組。
  createdDateTime / lastModifiedDateTime(最外層)
      OneDrive 伺服器記錄的「上傳到雲端的時間」。通常比較晚,不代表拍攝或原始時間。

登入方式(二選一,token 不要貼進任何對話或檔案):
  A) 環境變數 GRAPH_TOKEN:到 Graph Explorer 登入後複製 access token(約 1 小時有效)。
       Linux/macOS:  export GRAPH_TOKEN='...'
       PowerShell:   $env:GRAPH_TOKEN = '...'
  B) 環境變數 GRAPH_CLIENT_ID:自己在 Entra 註冊的應用程式(個人帳戶、
     「允許公用用戶端流程」開啟、委派權限 Files.Read 與 offline_access)。第一次執行會顯示裝置代碼,
     登入後把可續期的 refresh token 存在 ~/.cache/onedrive_times/token.json(權限 600,可用
     GRAPH_TOKEN_CACHE 改位置);之後執行與長時間執行中都會自動續期,不必再貼 token。

用法:
  python onedrive_times.py "資料夾/路徑"                      # 只列出雲端時間
  python onedrive_times.py "資料夾/路徑" --originals 本機原檔資料夾 --csv 報告.csv
路徑是從 OneDrive 根目錄算起,例如  "Pictures/旅行"。留空字串 "" 代表整個根目錄。
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sync_times as st  # noqa: E402  共用配對與時間工具

GRAPH = os.environ.get("GRAPH_BASE", "https://graph.microsoft.com/v1.0")
SELECT = "name,size,file,folder,video,createdDateTime,lastModifiedDateTime,fileSystemInfo"


# ---------------------------------------------------------------- 登入
def http_json(url, data=None, headers=None, method=None):
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


LOGIN_BASE = os.environ.get("GRAPH_LOGIN_BASE", "https://login.microsoftonline.com/consumers/oauth2/v2.0")
_AUTH = {}  # 用應用程式登入時的狀態:{"cid":..., "access":..., "refresh":..., "exp":...}


def _cache_path():
    return Path(os.environ.get("GRAPH_TOKEN_CACHE") or (Path.home() / ".cache" / "onedrive_times" / "token.json"))


def _save_cache():
    p = _cache_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({k: _AUTH[k] for k in ("access", "refresh", "exp")}), encoding="utf-8")
    os.chmod(p, 0o600)  # 只有自己能讀


def _store(resp):
    _AUTH["access"] = resp["access_token"]
    _AUTH["refresh"] = resp.get("refresh_token") or _AUTH.get("refresh")
    _AUTH["exp"] = time.time() + int(resp.get("expires_in", 3600)) - 120
    _save_cache()


def _refresh():
    form = {"grant_type": "refresh_token", "client_id": _AUTH["cid"], "refresh_token": _AUTH["refresh"]}
    if os.environ.get("GRAPH_SCOPE"):  # 沒指定就沿用登入時授予的權限(不要把讀寫降成唯讀)
        form["scope"] = os.environ["GRAPH_SCOPE"]
    body = urllib.parse.urlencode(form).encode()
    try:
        _store(http_json(LOGIN_BASE + "/token", data=body))
        return True
    except urllib.error.HTTPError as e:
        err = json.loads(e.read().decode("utf-8", "replace") or "{}")
        print(f"續期失敗:{err.get('error')}(可能已被撤銷或超過期限,需要重新登入)", file=sys.stderr)
        return False


def bearer(fallback=None):
    """目前可用的 access token。用應用程式登入時會在快過期前自動續期;否則回傳傳入的 token。"""
    if _AUTH.get("cid") and _AUTH.get("refresh") and time.time() >= _AUTH.get("exp", 0):
        _refresh()
    return _AUTH.get("access") or fallback


def get_token():
    tok = os.environ.get("GRAPH_TOKEN", "").strip()
    if tok:
        return tok
    cid = os.environ.get("GRAPH_CLIENT_ID", "").strip()
    if not cid:
        sys.exit("沒有登入資訊:請設定環境變數 GRAPH_TOKEN,或 GRAPH_CLIENT_ID(說明見檔案開頭)。")
    _AUTH["cid"] = cid
    try:
        _AUTH.update(json.loads(_cache_path().read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    if _AUTH.get("refresh"):
        if time.time() < _AUTH.get("exp", 0) or _refresh():
            return _AUTH["access"]
    scope = os.environ.get("GRAPH_SCOPE", "Files.Read offline_access")
    dc = http_json(LOGIN_BASE + "/devicecode", data=urllib.parse.urlencode({"client_id": cid, "scope": scope}).encode())
    print(dc.get("message") or f"請開啟 {dc['verification_uri']} 輸入代碼 {dc['user_code']}", flush=True)
    deadline = time.time() + int(dc.get("expires_in", 900))
    while time.time() < deadline:
        time.sleep(int(dc.get("interval", 5)))
        body = urllib.parse.urlencode({"grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                                       "client_id": cid, "device_code": dc["device_code"]}).encode()
        try:
            _store(http_json(LOGIN_BASE + "/token", data=body))
            return _AUTH["access"]
        except urllib.error.HTTPError as e:
            err = json.loads(e.read().decode("utf-8", "replace") or "{}").get("error")
            if err != "authorization_pending":
                sys.exit(f"登入失敗:{err}")
    sys.exit("登入逾時。")


# ---------------------------------------------------------------- Graph 讀取
def graph_get(url, token):
    for attempt in range(5):
        req = urllib.request.Request(url, headers={"Authorization": "Bearer " + bearer(token)})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            if isinstance(e, urllib.error.HTTPError):
                pass
            elif attempt < 4:  # 暫時性的網路錯誤:等一下重試
                time.sleep(2 ** attempt)
                continue
            else:
                sys.exit(f"網路錯誤,重試多次仍失敗:{e}")
            if e.code in (429, 503) and attempt < 4:
                time.sleep(int(e.headers.get("Retry-After", 2 ** attempt)))
                continue
            if e.code == 401:
                sys.exit("token 無效或已過期(401),請重新取得。")
            if e.code == 404:
                sys.exit("找不到該資料夾(404),請確認路徑是從 OneDrive 根目錄算起。")
            sys.exit(f"Graph 錯誤 {e.code}:{e.read().decode('utf-8', 'replace')[:300]}")
    sys.exit("重試多次仍失敗。")


def children_url(path):
    q = "?$top=200&$select=" + SELECT
    path = path.strip("/")
    if not path:
        return f"{GRAPH}/me/drive/root/children{q}"
    return f"{GRAPH}/me/drive/root:/{urllib.parse.quote(path)}:/children{q}"


def walk(path, token, recursive, exclude, only_video):
    """逐一產出 (相對路徑, driveItem)。"""
    url = children_url(path)
    walk.folders = getattr(walk, "folders", 0) + 1
    if walk.folders % 25 == 0:
        print(f"  …已掃描 {walk.folders} 個資料夾", file=sys.stderr, flush=True)
    while url:
        page = graph_get(url, token)
        for it in page.get("value", []):
            name = it["name"]
            rel = f"{path.strip('/')}/{name}".strip("/")
            if "folder" in it:
                if recursive and not any(x.lower() in name.lower() for x in exclude):
                    yield from walk(rel, token, recursive, exclude, only_video)
                continue
            if only_video and Path(name).suffix.lower() not in st.VIDEO:
                continue
            yield rel, it
        url = page.get("@odata.nextLink")


# ---------------------------------------------------------------- 時間工具
def iso_ns(s):
    if not s:
        return None
    d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return int(d.timestamp() * 1e9)


def show(s):
    ns = iso_ns(s)
    return "-" if ns is None else datetime.fromtimestamp(ns / 1e9).strftime("%Y-%m-%d %H:%M:%S")


def is_placeholder(ns):
    """1970 / 1601 / 1904 這類「沒有資料」的假日期。"""
    return ns is None or datetime.fromtimestamp(ns / 1e9, timezone.utc).year < 1990


# ---------------------------------------------------------------- 主程式
def main():
    ap = argparse.ArgumentParser(description="列出 OneDrive 檔案的雲端時間(唯讀),可與本機原檔比對")
    ap.add_argument("path", help="OneDrive 內的資料夾路徑(從根目錄算起),\"\" 代表根目錄")
    ap.add_argument("--originals", type=Path, help="本機原檔資料夾:有給才會配對並比對時間")
    ap.add_argument("--all-types", action="store_true", help="預設只看影片;加上這個連照片等也列出")
    ap.add_argument("--no-recursive", action="store_true", help="不要進入子資料夾")
    ap.add_argument("--exclude", action="append", default=[], metavar="名稱",
                    help="略過名稱含此字串的子資料夾(可重複使用,例如私人資料夾)")
    ap.add_argument("--strip-regex", default=st.DEFAULT_STRIP, help="配對用:要從檔名去掉的壓縮後綴")
    ap.add_argument("--tolerance", type=float, default=2.0, help="允許的時間誤差(秒)")
    ap.add_argument("--csv", type=Path, help="輸出 CSV")
    a = ap.parse_args()

    token = get_token()
    strip_re = re.compile(a.strip_regex, re.IGNORECASE)
    tol = int(a.tolerance * 1e9)

    items = list(walk(a.path, token, not a.no_recursive, a.exclude, not a.all_types))
    print(f"雲端找到 {len(items)} 個檔案\n")

    originals = {}
    if a.originals:
        if not a.originals.is_dir():
            sys.exit(f"找不到本機資料夾:{a.originals}")
        for p in st.list_media(a.originals.resolve()):
            originals.setdefault(st.pair_key(p, strip_re), []).append(p)

    rows, counts = [], {"一致": 0, "不一致": 0, "雲端時間缺漏": 0, "找不到原檔": 0, "多個原檔": 0}
    for rel, it in items:
        fsi = it.get("fileSystemInfo", {})
        c_cre, c_mod = fsi.get("createdDateTime"), fsi.get("lastModifiedDateTime")
        up_mod = it.get("lastModifiedDateTime")
        mod_ns = iso_ns(c_mod)
        flag, o_path, o_mod = "", "", ""
        if originals:
            cands = originals.get(st.pair_key(Path(rel), strip_re), [])
            # 排除「自己」(同名同大小視為同一支,不是原檔)
            cands = [p for p in cands if not (p.name == Path(rel).name and p.stat().st_size == it.get("size"))]
            if not cands:
                flag = "找不到原檔"
            elif len(cands) > 1:
                flag = "多個原檔"
            else:
                o = cands[0]
                so = o.stat()
                o_path, o_mod = str(o), datetime.fromtimestamp(so.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
                if is_placeholder(mod_ns):
                    flag = "雲端時間缺漏"
                elif abs(mod_ns - so.st_mtime_ns) <= tol:
                    flag = "一致"
                else:
                    flag = "不一致"
            counts[flag] += 1
        extra = ""
        if is_placeholder(mod_ns):
            extra = "  ⚠ 雲端檔案時間缺漏/為 1970 之類假日期"
        print(f"{rel}  ({it.get('size', 0) / 1e6:.1f} MB)")
        print(f"    檔案修改時間 {show(c_mod)}   檔案建立時間 {show(c_cre)}   上傳到雲端 {show(up_mod)}{extra}")
        if originals:
            print(f"    原檔 {o_path or '-'}  修改時間 {o_mod or '-'}  → {flag}")
        rows.append([rel, it.get("size"), c_mod, c_cre, up_mod, o_path, o_mod, flag])

    if originals:
        print("\n---- 摘要 ----")
        for k, v in counts.items():
            print(f"{k}:{v}")
    if a.csv:
        with open(a.csv, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["雲端路徑", "大小", "檔案修改時間(UTC)", "檔案建立時間(UTC)", "上傳到雲端(UTC)",
                        "本機原檔", "原檔修改時間(本機時區)", "結果"])
            w.writerows(rows)
        print(f"\nCSV 已存到 {a.csv}")
    if originals and counts["不一致"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
