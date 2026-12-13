#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""唯讀掃描 OneDrive 影片「檔案內部」的拍攝時間(mvhd creation_time、Apple creationdate)。

只用 HTTP Range 讀檔頭和 moov 區塊,不下載整支影片。平行、可續跑(輸出檔已有的路徑會跳過)。
輸入是 onedrive_times.py --csv 產生的清單(第 1 欄路徑,第 2 欄大小)。輸出一列一支:
  路徑、大小、雲端建立時間、雲端修改時間、內部時間(UTC)、Apple日期(UTC)、建議拍攝時間(UTC)、依據、結果
建議拍攝時間:有 Apple 日期用它,否則用 mvhd;1904 空值、1970 以前、比現在晚的視為不可用。
登入同 onedrive_times.py(Files.Read 即可)。

用法:
  python onedrive_scan_internal_times.py 清單.csv --out 結果.csv [--workers 8] [--exclude-csv 已處理清單.csv] [--limit N]
"""
from __future__ import annotations

import argparse
import csv
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import onedrive_container_time as oc  # noqa: E402
import onedrive_fix_times as ff  # noqa: E402
import onedrive_restore_container_time as rc  # noqa: E402
import onedrive_times as ot  # noqa: E402

HEAD = ["路徑", "大小", "雲端建立時間", "雲端修改時間", "內部時間(UTC)", "Apple日期(UTC)", "建議拍攝時間(UTC)", "依據", "結果"]
Z = "%Y-%m-%dT%H:%M:%SZ"


def scan(path, token):
    last = "讀取失敗"
    for attempt in range(3):
        try:
            item = rc.retry(lambda: ff.get_item(path, token))
            if not item:
                return [path, "", "", "", "", "", "", "", "略過(找不到檔案)"]
            fs = item["fileSystemInfo"]
            src, why = oc.open_cloud(path, token)
            if not src:
                last = "讀取失敗:" + why
                continue
            info = oc.inspect(src)
            base = [path, item["size"], fs["createdDateTime"], fs["lastModifiedDateTime"]]
            if info is None:
                return base + ["", "", "", "", "無法解析(找不到 moov)"]
            mv = info["mvhd"].astimezone(timezone.utc) if info.get("mvhd") else None
            ap = None
            if info.get("apple"):
                try:
                    ap = datetime.strptime(info["apple"], "%Y-%m-%dT%H:%M:%S%z").astimezone(timezone.utc)
                except ValueError:
                    ap = None
            now = datetime.now(timezone.utc)
            ok = lambda d: d is not None and 1990 <= d.year and d <= now  # noqa: E731
            best, why = (ap, "Apple") if ok(ap) else ((mv, "內部時間") if ok(mv) else (None, ""))
            res = "OK" if best else ("內部時間為空或不合理" if (mv or ap or info.get("has_mvhd")) else "沒有內部時間")
            f = lambda d: d.strftime(Z) if d else ""  # noqa: E731
            return base + [f(mv), f(ap), f(best), why, res]
        except Exception as e:  # noqa: BLE001
            last = "讀取失敗:" + str(e)[:80]
            time.sleep(2 * (attempt + 1))
    return [path, "", "", "", "", "", "", "", last]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv")
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--exclude-csv", action="append", default=[], help="其第 1 欄路徑要略過(可重複;不管有沒有標題列)")
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    token = ot.get_token()
    skip = set()
    for p in a.exclude_csv:
        skip |= {r[0] for r in csv.reader(open(p, encoding="utf-8-sig")) if r}
    paths = [r[0] for r in list(csv.reader(open(a.csv, encoding="utf-8-sig")))[1:] if r and r[0] not in skip]
    out = Path(a.out)
    if out.exists():
        paths = [p for p in paths if p not in {r["路徑"] for r in csv.DictReader(open(out, encoding="utf-8-sig")) if not r["結果"].startswith("讀取失敗")}]
    if a.limit:
        paths = paths[:a.limit]
    new = not out.exists()
    f = open(out, "a", newline="", encoding="utf-8-sig")
    w, lock, n = csv.writer(f), threading.Lock(), [0]
    if new:
        w.writerow(HEAD)

    def job(p):
        row = scan(p, token)
        with lock:
            w.writerow(row)
            f.flush()
            n[0] += 1
            if n[0] % 100 == 0:
                print(f"[{n[0]}/{len(paths)}]", flush=True)

    with ThreadPoolExecutor(a.workers) as ex:
        list(ex.map(job, paths))
    print(f"\n完成 {n[0]} 支。結果:{out}")


if __name__ == "__main__":
    main()
