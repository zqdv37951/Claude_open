#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""依清單批次修改 OneDrive 檔案的「建立時間」(fileSystemInfo.createdDateTime),修改時間原樣保留。

清單 CSV 需要兩欄:路徑(從 OneDrive 根目錄算起)、建議建立時間(UTC,例如 2019-08-03T05:00:34Z)。
預設只預覽;--apply 才寫入。寫入前先把目前的建立/修改時間存成備份 CSV,寫完逐支讀回核對。
可平行:同一份清單開多個程序,各給 --shard k/n 與不同的 --log。登入同 onedrive_times.py(需要 Files.ReadWrite)。

用法:
  python onedrive_set_created.py 清單.csv --log 紀錄.csv [--apply] [--shard k/n] [--limit N]
"""
from __future__ import annotations

import argparse
import csv
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import onedrive_fix_times as ff  # noqa: E402
import onedrive_restore_container_time as rc  # noqa: E402
import onedrive_times as ot  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv")
    ap.add_argument("--log", required=True)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--shard", default="")
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    token = ot.get_token()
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
