#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 Dropbox 檔案複製到 OneDrive(不刪來源)。

來源是 Dropbox 連接器給的「單次、15 分鐘內有效」下載連結,所以流程是分批的:
  1. 用 manifest.json(list_folder 遞迴列出的結果)知道每個 file_id 的相對路徑、大小、修改時間。
  2. 每批把「file_id<空白>下載連結」一行一個寫進文字檔,交給本程式。
  3. 本程式平行下載 → 核對大小 → 用上傳工作階段上傳到 OneDrive(建立/修改時間設成 Dropbox 的 client_modified)
     → 讀回核對大小。已完成的(紀錄檔裡 ok)會略過。

用法:
  GRAPH_CLIENT_ID=... GRAPH_SCOPE="Files.ReadWrite offline_access" GRAPH_TOKEN_CACHE=token.json \
  python dropbox_to_onedrive.py --manifest manifest.json --dest FromDropbox --log log.jsonl links.txt [--jobs 6]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import onedrive_times as ot  # noqa: E402

GRAPH = "https://graph.microsoft.com/v1.0"
CHUNK = 320 * 1024 * 30  # 9.8 MB,必須是 320 KiB 的倍數
MOUNTS = {"100039372": "番薯", "96428385": "ShareFolder", "1374643590": "清交成讀書會———柚子羊喜德"}
HOME_NS = "96417836"
LOCK = threading.Lock()


def rel_path(p):
    ns, rel = p[3:].split("//", 1)
    return rel if ns == HOME_NS else MOUNTS[ns] + "/" + rel


def api(method, url, data=None, headers=None, ok=(200, 201, 202, 204), tries=6):
    for i in range(tries):
        h = {"Authorization": "Bearer " + ot.bearer()}
        h.update(headers or {})
        req = urllib.request.Request(url, data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                body = r.read()
                return r.status, (json.loads(body) if body[:1] in (b"{", b"[") else body)
        except urllib.error.HTTPError as e:
            body = e.read()
            if e.code in (429, 500, 502, 503, 504):
                time.sleep(min(int(e.headers.get("Retry-After", 5)), 60) if e.code == 429 else 3 * (i + 1))
                continue
            if e.code == 401 and i < 2:
                ot._AUTH["exp"] = 0
                continue
            raise RuntimeError(f"{method} {url[:80]} -> {e.code} {body[:200]!r}")
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            time.sleep(3 * (i + 1))
    raise RuntimeError(f"{method} {url[:80]} 重試用盡")


def quote_path(p):
    return "/".join(urllib.parse.quote(s, safe="") for s in p.split("/"))


def download(url, dest, size):
    for i in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url), timeout=300) as r, open(dest, "wb") as f:
                while True:
                    b = r.read(1 << 20)
                    if not b:
                        break
                    f.write(b)
            got = os.path.getsize(dest)
            if got == size:
                return
            raise RuntimeError(f"大小不符 {got} != {size}")
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"下載失敗 HTTP {e.code}(連結可能已用過或過期)")
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            time.sleep(3)
    raise RuntimeError("下載重試用盡")


def upload(local, remote, size, stamp):
    fsi = {"createdDateTime": stamp, "lastModifiedDateTime": stamp}
    base = f"{GRAPH}/me/drive/root:/{quote_path(remote)}"
    if size == 0:
        _, item = api("PUT", base + ":/content?@microsoft.graph.conflictBehavior=replace", data=b"", headers={"Content-Type": "application/octet-stream"})
        _, item = api("PATCH", f"{GRAPH}/me/drive/items/{item['id']}", data=json.dumps({"fileSystemInfo": fsi}).encode(), headers={"Content-Type": "application/json"})
        return item
    body = json.dumps({"item": {"@microsoft.graph.conflictBehavior": "replace", "fileSystemInfo": fsi}}).encode()
    _, sess = api("POST", base + ":/createUploadSession", data=body, headers={"Content-Type": "application/json"})
    up = sess["uploadUrl"]
    with open(local, "rb") as f:
        pos = 0
        while pos < size:
            chunk = f.read(CHUNK)
            end = pos + len(chunk) - 1
            for i in range(6):
                req = urllib.request.Request(up, data=chunk, method="PUT", headers={
                    "Content-Length": str(len(chunk)), "Content-Range": f"bytes {pos}-{end}/{size}"})
                try:
                    with urllib.request.urlopen(req, timeout=300) as r:
                        res = r.read()
                        last = json.loads(res) if res[:1] == b"{" else {}
                    break
                except urllib.error.HTTPError as e:
                    if e.code in (429, 500, 502, 503, 504) and i < 5:
                        time.sleep(3 * (i + 1))
                        continue
                    raise RuntimeError(f"上傳分段失敗 {e.code} {e.read()[:200]!r}")
                except (urllib.error.URLError, TimeoutError, ConnectionError):
                    if i == 5:
                        raise
                    time.sleep(3 * (i + 1))
            pos = end + 1
    return last


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("links")
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--dest", default="FromDropbox")
    ap.add_argument("--log", required=True)
    ap.add_argument("--jobs", type=int, default=6)
    a = ap.parse_args()

    ot.get_token()
    man = {x["file_id"]: x for x in json.load(open(a.manifest, encoding="utf-8"))}
    done = set()
    if os.path.exists(a.log):
        for ln in open(a.log, encoding="utf-8"):
            try:
                r = json.loads(ln)
            except ValueError:
                continue
            if r.get("status") == "ok":
                done.add(r["id"])
    todo = []
    for ln in open(a.links, encoding="utf-8"):
        parts = ln.split()
        if len(parts) != 2:
            continue
        fid, url = parts
        if fid not in man:
            print("清單裡沒有", fid, file=sys.stderr)
            continue
        if fid in done:
            continue
        todo.append((fid, url))

    tmp = tempfile.mkdtemp(prefix="dbx_")

    def one(item):
        fid, url = item
        x = man[fid]
        size = x["file"].get("size", 0)
        rel = rel_path(x["path"])
        remote = f"{a.dest}/{rel}"
        stamp = x.get("client_modified") or x.get("modified_time")
        rec = {"id": fid, "path": rel, "size": size, "client_modified": stamp}
        local = os.path.join(tmp, fid.replace(":", "_"))
        try:
            download(url, local, size)
            it = upload(local, remote, size, stamp)
            _, chk = api("GET", f"{GRAPH}/me/drive/root:/{quote_path(remote)}?select=id,size,fileSystemInfo")
            if chk.get("size") != size:
                raise RuntimeError(f"讀回大小不符 {chk.get('size')} != {size}")
            rec.update(status="ok", od_id=chk["id"], od_modified=chk["fileSystemInfo"].get("lastModifiedDateTime"))
        except Exception as e:  # noqa: BLE001
            rec.update(status="fail", error=str(e)[:300])
        finally:
            try:
                os.remove(local)
            except OSError:
                pass
        with LOCK:
            with open(a.log, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            print(rec["status"], rel, flush=True)
        return rec["status"]

    with ThreadPoolExecutor(a.jobs) as ex:
        res = list(ex.map(one, todo))
    print(f"本批 {len(res)} 筆:成功 {res.count('ok')},失敗 {res.count('fail')}", flush=True)


if __name__ == "__main__":
    main()
