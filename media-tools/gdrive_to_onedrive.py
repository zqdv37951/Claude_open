#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 Google Drive 的一個資料夾(含子資料夾)複製到 OneDrive,保留結構、時間,並用雜湊值核對。不刪除來源。

- Google 端:用 OAuth access token(--gd-token-file 的 JSON,欄位 access_token)。
- OneDrive 端:同 onedrive_times.py 登入(需要 Files.ReadWrite)。
- 每個檔案:下載 → 本機算 md5 與 Google 的 md5Checksum 比對 → 上傳(同名已存在就不覆寫,記為「已存在」)→
  讀回比對大小與 sha1。OneDrive 的修改時間 = Google 的 modifiedTime;建立時間 = 檔案內的拍攝時間
  (exiftool 讀 DateTimeOriginal / CreateDate,以 UTC 為準,讀不到就用 modifiedTime)。
- 預設只預覽;--apply 才會寫入。Google 原生文件(Docs/Sheets 等)沒有原檔可下載,會列為略過。

用法:
  python gdrive_to_onedrive.py --gd-folder-id ID --dest "OneDrive/目的資料夾" --gd-token-file token.json --log 紀錄.csv [--apply]
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import onedrive_fix_times as ff  # noqa: E402
import onedrive_restore_container_time as rc  # noqa: E402
import onedrive_times as ot  # noqa: E402

GAPI = "https://www.googleapis.com/drive/v3/"
FIELDS = "id,name,mimeType,size,md5Checksum,createdTime,modifiedTime"


def gget(path, tok, **q):
    req = urllib.request.Request(GAPI + path + "?" + urllib.parse.urlencode(q), headers={"Authorization": "Bearer " + tok})
    return rc.retry(lambda: json.loads(urllib.request.urlopen(req, timeout=60).read()))


def list_tree(root_id, tok):
    """回傳 (資料夾相對路徑清單, 檔案清單[(相對資料夾, 檔案資訊)])。"""
    folders, files, stack = [], [], [(root_id, "")]
    while stack:
        fid, rel = stack.pop()
        pt = None
        while True:
            q = dict(q=f"'{fid}' in parents and trashed=false", fields=f"nextPageToken,files({FIELDS})", pageSize=1000)
            if pt:
                q["pageToken"] = pt
            r = gget("files", tok, **q)
            for f in r["files"]:
                if f["mimeType"] == "application/vnd.google-apps.folder":
                    sub = f"{rel}/{f['name']}".strip("/")
                    folders.append(sub)
                    stack.append((f["id"], sub))
                else:
                    files.append((rel, f))
            pt = r.get("nextPageToken")
            if not pt:
                break
    return folders, files


def capture_time(path, fallback):
    try:
        out = subprocess.run(["exiftool", "-s3", "-api", "QuickTimeUTC=1", "-d", "%Y-%m-%dT%H:%M:%SZ", "-DateTimeOriginal", "-CreateDate", str(path)],
                             capture_output=True, text=True, timeout=60).stdout.split()
        for x in out:
            if x.startswith(("19", "20")) and x[:4] >= "1990" and x <= datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"):
                return x
    except Exception:  # noqa: BLE001
        pass
    return fallback


def od_mkdir(path, token):
    """確保 OneDrive 資料夾存在(逐層建立,已存在就略過)。"""
    parts = path.strip("/").split("/")
    for i in range(1, len(parts) + 1):
        p = "/".join(parts[:i])
        if rc.retry(lambda: ff.get_item(p, token)):
            continue
        parent = "/".join(parts[:i - 1])
        url = f"{ot.GRAPH}/me/drive/root/children" if not parent else f"{ot.GRAPH}/me/drive/root:/{urllib.parse.quote(parent)}:/children"
        body = json.dumps({"name": parts[i - 1], "folder": {}, "@microsoft.graph.conflictBehavior": "fail"}).encode()
        req = urllib.request.Request(url, data=body, method="POST", headers={"Authorization": "Bearer " + ot.bearer(token), "Content-Type": "application/json"})
        try:
            urllib.request.urlopen(req, timeout=60)
        except urllib.error.HTTPError as e:
            if e.code != 409:
                raise


def od_upload_new(remote, local, created, modified, token):
    body = json.dumps({"item": {"@microsoft.graph.conflictBehavior": "fail",
                                "fileSystemInfo": {"createdDateTime": created, "lastModifiedDateTime": modified}}}).encode()

    def start():
        req = urllib.request.Request(f"{ot.GRAPH}/me/drive/root:/{urllib.parse.quote(remote)}:/createUploadSession", data=body, method="POST",
                                     headers={"Authorization": "Bearer " + ot.bearer(token), "Content-Type": "application/json"})
        return json.loads(urllib.request.urlopen(req, timeout=60).read())["uploadUrl"]
    url = rc.retry(start)
    total = Path(local).stat().st_size
    with open(local, "rb") as f:
        off = 0
        if total == 0:
            return
        while off < total:
            data = f.read(rc.CHUNK)
            hdr = {"Content-Length": str(len(data)), "Content-Range": f"bytes {off}-{off + len(data) - 1}/{total}"}
            rc.retry(lambda: urllib.request.urlopen(urllib.request.Request(url, data=data, method="PUT", headers=hdr), timeout=300).status)
            off += len(data)


def od_md5(remote, token):
    """把 OneDrive 上的檔案下載回來算 md5。"""
    class NoRedir(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    j = rc.retry(lambda: ff.get_item(remote, token))

    def go():
        try:
            urllib.request.build_opener(NoRedir).open(urllib.request.Request(
                f"{ot.GRAPH}/me/drive/items/{j['id']}/content", headers={"Authorization": "Bearer " + ot.bearer(token)}), timeout=60)
            raise RuntimeError("沒有取得下載轉址")
        except urllib.error.HTTPError as e:
            loc = e.headers.get("Location")
            if e.code not in (301, 302, 303, 307, 308) or not loc:
                raise
        h = hashlib.md5()
        with urllib.request.urlopen(loc, timeout=180) as r:
            while True:
                b = r.read(1 << 20)
                if not b:
                    break
                h.update(b)
        return h.hexdigest()
    return rc.retry(go)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--gd-folder-id", required=True)
    ap.add_argument("--dest", required=True)
    ap.add_argument("--gd-token-file", required=True)
    ap.add_argument("--log", required=True)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    gtok = json.load(open(a.gd_token_file))["access_token"]
    token = ot.get_token()
    folders, files = list_tree(a.gd_folder_id, gtok)
    total = sum(int(f.get("size") or 0) for _, f in files)
    print(f"Google 端:{len(folders)} 個子資料夾、{len(files)} 個檔案、{total / 1e6:.1f} MB", flush=True)
    dest = a.dest.strip("/")
    if a.apply:
        od_mkdir(dest, token)
        for sub in sorted(folders):
            od_mkdir(f"{dest}/{sub}", token)
    lf = open(a.log, "w", newline="", encoding="utf-8-sig")
    w, lock = csv.writer(lf), threading.Lock()
    w.writerow(["OneDrive路徑", "Google檔案id", "大小", "md5", "OneDrive建立時間", "OneDrive修改時間", "結果"])
    cnt = {"ok": 0, "bad": 0}

    def job(item):
        rel, f = item
        remote = f"{dest}/{rel}/{f['name']}".replace("//", "/")
        c = m = ""
        try:
            if f["mimeType"].startswith("application/vnd.google-apps"):
                res = "略過:Google 原生文件,沒有原檔可下載"
            elif not a.apply:
                res = "預覽:會複製"
            elif (ex_item := rc.retry(lambda: ff.get_item(remote, token))) and ex_item["size"] == int(f.get("size") or 0):
                res = "已存在(大小相同,不覆寫)"
            else:
                replace_id = ex_item["id"] if ex_item else None  # 已存在但大小不符(多半是中斷的上傳留下的空殼)→ 覆寫補齊
                with tempfile.TemporaryDirectory() as td:
                    loc = Path(td) / "f"
                    req = urllib.request.Request(GAPI + f"files/{f['id']}?alt=media", headers={"Authorization": "Bearer " + gtok})

                    def dl():
                        with urllib.request.urlopen(req, timeout=120) as r, open(loc, "wb") as o:
                            h = hashlib.md5()
                            while True:
                                b = r.read(1 << 20)
                                if not b:
                                    break
                                h.update(b)
                                o.write(b)
                            return h.hexdigest()
                    md5 = rc.retry(dl)
                    if f.get("md5Checksum") and md5 != f["md5Checksum"]:
                        raise RuntimeError("下載內容 md5 與 Google 不符")
                    m = f["modifiedTime"][:19] + "Z"
                    c = capture_time(loc, m)
                    if replace_id:
                        rc.upload(replace_id, loc, c, m, token)
                    else:
                        od_upload_new(remote, loc, c, m, token)
                    sha1 = hashlib.sha1(loc.read_bytes()).hexdigest().upper()
                    after = None
                    for _ in range(4):
                        after = rc.retry(lambda: ot.graph_get(f"{ot.GRAPH}/me/drive/root:/{urllib.parse.quote(remote)}?$select=size,file,fileSystemInfo", token))
                        if after["size"] == int(f.get("size") or 0):
                            break
                        import time
                        time.sleep(2)
                    if after["size"] != int(f.get("size") or 0):
                        raise RuntimeError("上傳後大小不符")
                    h1 = ((after.get("file") or {}).get("hashes") or {}).get("sha1Hash", "")
                    if h1:
                        if h1.upper() != sha1:
                            raise RuntimeError("OneDrive sha1 不符")
                        res = "完成(已核對 md5/sha1/大小)"
                    else:  # OneDrive 沒有回 sha1:改成把副本下載回來比 md5,不能默默略過
                        if od_md5(remote, token) != md5:
                            raise RuntimeError("下載回來的 md5 不符")
                        res = "完成(已核對 md5/大小,OneDrive 無 sha1,改用下載回來比對)"
        except Exception as e:  # noqa: BLE001
            res = "失敗:" + str(e)[:120]
        with lock:
            w.writerow([remote, f["id"], f.get("size", ""), f.get("md5Checksum", ""), c, m, res])
            lf.flush()
            cnt["bad" if res.startswith("失敗") else "ok"] += 1
            if res.startswith("失敗"):
                print(res, remote[-50:], flush=True)

    with ThreadPoolExecutor(a.workers) as ex:
        list(ex.map(job, files))
    print(f"\n成功/可處理 {cnt['ok']},失敗 {cnt['bad']}。紀錄:{a.log}")


if __name__ == "__main__":
    main()
