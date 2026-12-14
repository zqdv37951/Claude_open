#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""唯讀列出 OneDrive 全部檔案,做成「總帳」CSV:路徑、大小、雲端建立/修改時間、雜湊值。

拍攝時間(photo)是 OneDrive 從 EXIF 取出的 takenDateTime(UTC);沒有 EXIF 的照片是空的。
雜湊值(sha1 / quickXor)讓檔案日後被複製、搬移、改名、重新上傳後,仍能認出是同一份內容。
平行遍歷資料夾(每個資料夾一個工作)。--exclude 的子資料夾整個略過(私人資料夾請務必排除)。
個人帳號是否回傳雜湊值要看實際結果;沒有的欄位會留空。登入同 onedrive_times.py(Files.Read 即可)。

用法:
  python onedrive_ledger.py "" --out 總帳.csv --exclude 私人資料夾關鍵字 [--workers 8] [--ext mp4 --ext jpg]
"""
from __future__ import annotations

import argparse
import csv
import sys
import threading
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import onedrive_times as ot  # noqa: E402

SEL = "name,size,file,folder,photo,createdDateTime,lastModifiedDateTime,fileSystemInfo,id"
HEAD = ["路徑", "副檔名", "大小", "雲端建立時間", "雲端修改時間", "上傳時間", "sha1", "quickXor", "項目id", "拍攝時間(photo)", "相機"]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("path")
    ap.add_argument("--out", required=True)
    ap.add_argument("--exclude", action="append", default=[])
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--ext", action="append", default=[], help="只收這些副檔名(可重複;不給就全收)")
    a = ap.parse_args()
    token = ot.get_token()
    want = {"." + e.lower().lstrip(".") for e in a.ext}
    f = open(a.out, "w", newline="", encoding="utf-8-sig")
    w, lock = csv.writer(f), threading.Lock()
    w.writerow(HEAD)
    count = {"files": 0, "folders": 0}
    pending, done_ev = [0], threading.Event()
    ex = ThreadPoolExecutor(a.workers)

    def submit(p):
        with lock:
            pending[0] += 1
        ex.submit(task, p)

    def task(path):
        try:
            q = "?$top=200&$select=" + SEL
            p = path.strip("/")
            url = f"{ot.GRAPH}/me/drive/root/children{q}" if not p else f"{ot.GRAPH}/me/drive/root:/{urllib.parse.quote(p)}:/children{q}"
            subs = []
            while url:
                page = ot.graph_get(url, token)
                rows = []
                for it in page.get("value", []):
                    rel = f"{p}/{it['name']}".strip("/")
                    if "folder" in it:
                        if not any(x.lower() in it["name"].lower() for x in a.exclude):
                            subs.append(rel)
                        continue
                    ext = Path(it["name"]).suffix.lower()
                    if want and ext not in want:
                        continue
                    h = (it.get("file") or {}).get("hashes") or {}
                    fs = it.get("fileSystemInfo") or {}
                    rows.append([rel, ext, it.get("size", ""), fs.get("createdDateTime", ""), fs.get("lastModifiedDateTime", ""),
                                 it.get("lastModifiedDateTime", ""), h.get("sha1Hash", ""), h.get("quickXorHash", ""), it.get("id", ""),
                                 (it.get("photo") or {}).get("takenDateTime", ""),
                                 " ".join(x for x in ((it.get("photo") or {}).get("cameraMake"), (it.get("photo") or {}).get("cameraModel")) if x)])
                with lock:
                    w.writerows(rows)
                    count["files"] += len(rows)
                url = page.get("@odata.nextLink")
            with lock:
                count["folders"] += 1
                if count["folders"] % 50 == 0:
                    print(f"  已掃 {count['folders']} 個資料夾、{count['files']} 個檔案", flush=True)
            for s in subs:
                submit(s)
        except BaseException as e:  # noqa: BLE001
            print(f"  資料夾失敗:{path[-40:]} {str(e)[:80]}", flush=True)
        finally:
            with lock:
                pending[0] -= 1
                if pending[0] == 0:
                    done_ev.set()

    submit(a.path)
    done_ev.wait()
    ex.shutdown()
    f.close()
    print(f"\n完成:{count['folders']} 個資料夾、{count['files']} 個檔案。結果:{a.out}")


if __name__ == "__main__":
    main()
