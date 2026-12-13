#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""依清單批次修改 OneDrive 檔案的「建立時間」(fileSystemInfo.createdDateTime),修改時間原樣保留。

清單 CSV 需要兩欄:路徑(從 OneDrive 根目錄算起)、建議建立時間(UTC,例如 2019-08-03T05:00:34Z)。
快速模式(量大時用):再加兩欄「項目id」「修改時間(前)」,就不必先查一次,直接用 id 一併送「建立時間 + 原本的修改時間」(只送建立時間會讓修改時間被重設),
並用回應內容核對(建立時間符合、修改時間沒變);可用 --workers 多執行緒。
預設只預覽;--apply 才寫入。寫入前先把目前的建立/修改時間存成備份 CSV,寫完逐支讀回核對。
可平行:同一份清單開多個程序,各給 --shard k/n 與不同的 --log。登入同 onedrive_times.py(需要 Files.ReadWrite)。

用法:
  python onedrive_set_created.py 清單.csv --log 紀錄.csv [--apply] [--shard k/n] [--limit N]
"""
from __future__ import annotations

import argparse
import csv
import sys
import threading
import time
import json
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import onedrive_fix_times as ff  # noqa: E402
import onedrive_restore_container_time as rc  # noqa: E402
import onedrive_times as ot  # noqa: E402


def fast_one(path, target, item_id, mod_before, token):
    # 注意:只送建立時間時,OneDrive 會把修改時間重設成伺服器上的值,所以一定要連修改時間一起送
    fsi = {"createdDateTime": target}
    if mod_before:
        fsi["lastModifiedDateTime"] = mod_before
    body = json.dumps({"fileSystemInfo": fsi}).encode()
    for attempt in range(5):
        req = urllib.request.Request(f"{ot.GRAPH}/me/drive/items/{item_id}", data=body, method="PATCH",
                                     headers={"Authorization": "Bearer " + ot.bearer(token), "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                j = json.loads(r.read().decode("utf-8"))
            fs = j.get("fileSystemInfo", {})
            c1, m1 = fs.get("createdDateTime", ""), fs.get("lastModifiedDateTime", "")
            if c1 != target:
                return c1, m1, f"失敗:建立時間讀回不符 {c1}"
            if mod_before and m1 != mod_before:
                return c1, m1, f"失敗:修改時間被改動 {mod_before} → {m1}"
            return c1, m1, "完成"
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504) and attempt < 4:
                time.sleep(int(e.headers.get("Retry-After", 2 ** attempt)))
                continue
            return "", "", f"失敗:HTTP {e.code} {e.read().decode('utf-8', 'replace')[:80]}"
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            if attempt < 4:
                time.sleep(2 ** attempt)
                continue
            return "", "", f"失敗:{str(e)[:80]}"
    return "", "", "失敗:重試多次仍失敗"


def main_fast(a, token):
    rd = csv.DictReader(open(a.csv, encoding="utf-8-sig"))
    rows = [(r["路徑"], r["建議建立時間"], r["項目id"], r.get("修改時間(前)", ""), r.get("目前建立時間", "")) for r in rd]
    done = set()
    if Path(a.log).exists():
        done = {x["路徑"] for x in csv.DictReader(open(a.log, encoding="utf-8-sig")) if x["結果"] == "完成"}
    rows = [r for r in rows if r[0] not in done]
    if a.shard:
        k, n = (int(x) for x in a.shard.split("/"))
        rows = rows[k::n]
    if a.limit:
        rows = rows[:a.limit]
    new = not Path(a.log).exists()
    f = open(a.log, "a", newline="", encoding="utf-8-sig")
    w, lock, cnt = csv.writer(f), threading.Lock(), {"ok": 0, "bad": 0, "n": 0}
    if new:
        w.writerow(["路徑", "項目id", "建立時間(前)", "建立時間(後)", "修改時間(前)", "修改時間(後)", "結果"])

    def job(r):
        path, target, iid, mb, cb = r
        if a.apply:
            c1, m1, res = fast_one(path, target, iid, mb, token)
        else:
            c1, m1, res = "", "", "預覽:會改"
        with lock:
            w.writerow([path, iid, cb, c1, mb, m1, res])
            cnt["ok" if res in ("完成", "預覽:會改") else "bad"] += 1
            cnt["n"] += 1
            if res.startswith("失敗") or cnt["n"] % 500 == 0:
                print(f"[{cnt['n']}/{len(rows)}] {res[:60]} {path[-40:]}", flush=True)
            f.flush()

    with ThreadPoolExecutor(a.workers) as ex:
        list(ex.map(job, rows))
    print(f"\n成功/可處理 {cnt['ok']},失敗 {cnt['bad']}。紀錄:{a.log}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv")
    ap.add_argument("--log", required=True)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--shard", default="")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=1, help="快速模式的執行緒數")
    a = ap.parse_args()
    token = ot.get_token()
    if "項目id" in (csv.reader(open(a.csv, encoding="utf-8-sig")).__next__()):
        return main_fast(a, token)
    rows = list(csv.reader(open(a.csv, encoding="utf-8-sig")))[1:]
    rows = [(r[0], r[1]) for r in rows if r and r[0] and r[1]]
    done = set()
    if Path(a.log).exists():
        done = {x["路徑"] for x in csv.DictReader(open(a.log, encoding="utf-8-sig")) if x["結果"] in ("完成", "已是目標值")}
    rows = [r for r in rows if r[0] not in done]
    if a.shard:
        k, n = (int(x) for x in a.shard.split("/"))
        rows = rows[k::n]
    if a.limit:
        rows = rows[:a.limit]
    new = not Path(a.log).exists()
    f = open(a.log, "a", newline="", encoding="utf-8-sig")
    w = csv.writer(f)
    if new:
        w.writerow(["路徑", "項目id", "建立時間(前)", "建立時間(後)", "修改時間(前)", "修改時間(後)", "結果"])
    ok = bad = 0
    for i, (path, target) in enumerate(rows, 1):
        res, item, c0, m0, c1, m1 = "", "", "", "", "", ""
        try:
            item = rc.retry(lambda: ff.get_item(path, token))
            if not item:
                raise RuntimeError("找不到檔案")
            c0, m0 = item["fileSystemInfo"]["createdDateTime"], item["fileSystemInfo"]["lastModifiedDateTime"]
            if c0 == target:
                res = "已是目標值"
            elif not a.apply:
                res = "預覽:會改"
            else:
                good, msg = ff.patch_times(item["id"], target, m0, token)
                if not good:
                    raise RuntimeError(msg)
                for _ in range(3):
                    after = ff.get_item(path, token)["fileSystemInfo"]
                    c1, m1 = after["createdDateTime"], after["lastModifiedDateTime"]
                    if c1 == target and m1 == m0:
                        break
                    time.sleep(2)
                if c1 != target:
                    raise RuntimeError(f"建立時間讀回不符:{c1}")
                if m1 != m0:
                    raise RuntimeError(f"修改時間被改動:{m0} → {m1}")
                res = "完成"
            ok += 1
        except Exception as e:  # noqa: BLE001
            res, bad = "失敗:" + str(e)[:150], bad + 1
        w.writerow([path, item["id"] if item else "", c0, c1, m0, m1, res])
        f.flush()
        if i % 20 == 0 or res.startswith("失敗"):
            print(f"[{i}/{len(rows)}] {res[:50]} {path[-40:]}", flush=True)
    print(f"\n成功/可處理 {ok},失敗 {bad}。紀錄:{a.log}")


if __name__ == "__main__":
    main()
