#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 OneDrive 上「原檔」的雲端時間,直接寫到「壓縮檔」的雲端時間。(不下載、不重新上傳)

做法:Microsoft Graph 的 PATCH /me/drive/items/{id},只改 fileSystemInfo 裡的
createdDateTime 與 lastModifiedDateTime(同步用戶端自己用的欄位),檔案內容完全不動。
只改壓縮檔,原檔不會被修改。預設只預覽,加 --apply 才會真的寫入。

需要的資料:先用 onedrive_times.py --csv 掃出清單(--all-types 可連照片),再把該 CSV 交給本腳本。
本腳本會對每一組重新向雲端讀取最新時間,不會只相信 CSV。

配對:同一個雲端資料夾內,檔名去掉壓縮後綴後相同(與 sync_times.py 相同規則)。
找不到原檔、或有多個原檔的壓縮檔會略過並列出。

登入:環境變數 GRAPH_TOKEN(需要 Files.ReadWrite 權限;只有 Files.Read 時預覽可以,寫入會被拒)。
寫入前會先把「舊的時間」存進備份 CSV(--backup),要還原時照著改回去即可。
寫入後會重新讀取驗證;有任何一支沒生效,結束碼是 1。

注意:
  * 這只改雲端。你電腦上已同步下來的副本,會在下次同步時跟著更新。
  * 影片檔案內部的 creation_time 不會被改(那需要下載、重新封裝、再上傳)。
  * 如果之後又有人改名、移動或重新上傳這個檔案,修改時間會再被更新。
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import onedrive_times as ot  # noqa: E402
import sync_times as st  # noqa: E402


def get_item(path, token):
    url = f"{ot.GRAPH}/me/drive/root:/{urllib.parse.quote(path)}?$select=id,name,size,fileSystemInfo"
    try:
        return ot.graph_get(url, token)
    except SystemExit:
        return None  # 找不到(可能已被改名或搬走)


def patch_times(item_id, created, modified, token):
    body = json.dumps({"fileSystemInfo": {"createdDateTime": created, "lastModifiedDateTime": modified}}).encode()
    req = urllib.request.Request(f"{ot.GRAPH}/me/drive/items/{item_id}", data=body, method="PATCH",
                                 headers={"Authorization": "Bearer " + ot.bearer(token), "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return True, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return False, f"HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:200]}"
    except Exception as e:  # noqa: BLE001
        return False, str(e)


def find_pairs(paths, manifests, strip_re, only=""):
    """回傳 [(壓縮檔路徑, [原檔路徑...])]。對照表(同資料夾內比對檔名)優先,其次靠檔名規則。"""
    groups = defaultdict(list)
    for p in paths:
        groups[(str(Path(p).parent), st.pair_key(Path(p), strip_re))].append(p)
    comp = [p for p in paths if st.make_key(Path(p), strip_re) != Path(p).stem.lower().strip()]
    manmap = {}
    for mf in manifests:
        for row in csv.DictReader(open(mf, encoding="utf-8-sig")):
            if row.get("新檔名") and row.get("原檔名"):
                manmap[row["新檔名"].strip().lower()] = row["原檔名"].strip().lower()
    bypath = {(str(Path(p).parent), Path(p).name.lower()): p for p in paths}
    for p in paths:
        if Path(p).name.lower() in manmap and p not in comp:
            comp.append(p)
    if only:
        comp = [p for p in comp if only in p]
    out = []
    for c in comp:
        explicit = bypath.get((str(Path(c).parent), manmap.get(Path(c).name.lower(), "")))
        out.append((c, [explicit] if explicit else
                    [o for o in groups[(str(Path(c).parent), st.pair_key(Path(c), strip_re))] if o != c]))
    return out


def main():
    ap = argparse.ArgumentParser(description="把 OneDrive 原檔的雲端時間寫到壓縮檔(只改雲端中繼資料)")
    ap.add_argument("csv", type=Path, help="onedrive_times.py --csv 產生的清單")
    ap.add_argument("--apply", action="store_true", help="真的寫入(預設只預覽)")
    ap.add_argument("--limit", type=int, default=0, help="最多處理幾組(第一次建議先用 1)")
    ap.add_argument("--manifest", type=Path, action="append", default=[],
                    help="壓縮對照表 CSV(需有「原檔名」「新檔名」兩欄);可重複使用。對照表優先於檔名規則")
    ap.add_argument("--only", default="", help="只處理路徑含此字串的壓縮檔")
    ap.add_argument("--no-created", action="store_true", help="只改修改時間,不改建立時間")
    ap.add_argument("--backup", type=Path, default=Path("onedrive_times_backup.csv"), help="寫入前的舊時間備份")
    ap.add_argument("--strip-regex", default=st.DEFAULT_STRIP)
    ap.add_argument("--tolerance", type=float, default=2.0)
    a = ap.parse_args()

    token = ot.get_token()
    strip_re = re.compile(a.strip_regex, re.IGNORECASE)
    tol = int(a.tolerance * 1e9)

    paths = [r[0] for r in list(csv.reader(open(a.csv, encoding="utf-8-sig")))[1:] if r]
    pairs = find_pairs(paths, a.manifest, strip_re, a.only)
    comp = [c for c, _ in pairs]

    plan, skipped, same = [], [], 0
    for c, cands in pairs:
        if len(cands) != 1:
            skipped.append((c, "找不到原檔" if not cands else f"有 {len(cands)} 個原檔"))
            continue
        ci, oi = get_item(c, token), get_item(cands[0], token)
        if not ci or not oi:
            skipped.append((c, "讀取雲端項目失敗(可能已改名或搬移)"))
            continue
        cf, of = ci.get("fileSystemInfo", {}), oi.get("fileSystemInfo", {})
        om, oc = of.get("lastModifiedDateTime"), of.get("createdDateTime")
        if not om or ot.is_placeholder(ot.iso_ns(om)):
            skipped.append((c, "原檔的雲端時間缺漏,不能當依據"))
            continue
        mod_ok = abs(ot.iso_ns(cf.get("lastModifiedDateTime")) - ot.iso_ns(om)) <= tol
        cre_ok = a.no_created or not oc or abs(ot.iso_ns(cf.get("createdDateTime")) - ot.iso_ns(oc)) <= tol
        if mod_ok and cre_ok:
            same += 1
            continue
        plan.append((c, cands[0], ci["id"], cf, om, None if a.no_created else oc))
        if a.limit and len(plan) >= a.limit:
            break

    print(("寫入模式" if a.apply else "預覽模式(不會改任何東西,加 --apply 才會寫入)")
          + f"\n壓縮檔 {len(comp)} 個:已一致 {same},需修正 {len(plan)},略過 {len(skipped)}\n")
    for c, o, _id, cf, om, oc in plan[:10 if not a.apply else 0]:
        print(f"{c}\n    現在 修改 {ot.show(cf.get('lastModifiedDateTime'))}  建立 {ot.show(cf.get('createdDateTime'))}"
              f"\n    將改 修改 {ot.show(om)}  建立 {ot.show(oc) if oc else '(不改)'}   ← {Path(o).name}")
    if not a.apply and len(plan) > 10:
        print(f"…其餘 {len(plan) - 10} 組未列出")
    for c, why in skipped[:20]:
        print(f"[略過] {c}  ({why})")

    bad = 0
    if a.apply and plan:
        with open(a.backup, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["雲端路徑", "item id", "舊修改時間(UTC)", "舊建立時間(UTC)", "新修改時間(UTC)", "新建立時間(UTC)"])
            for c, o, _id, cf, om, oc in plan:
                w.writerow([c, _id, cf.get("lastModifiedDateTime"), cf.get("createdDateTime"), om, oc or ""])
        print(f"舊時間已備份到 {a.backup}")
        done = 0
        for c, o, item_id, cf, om, oc in plan:
            body_c = oc or cf.get("createdDateTime")
            ok, info = patch_times(item_id, body_c, om, token)
            if ok:
                chk = None
                for _ in range(3):  # 讀回偶爾會暫時失敗,重試幾次
                    chk = get_item(c, token)
                    if chk:
                        break
                    time.sleep(2)
                got = ot.iso_ns(((chk or {}).get("fileSystemInfo") or {}).get("lastModifiedDateTime"))
                if got is None:
                    ok, info = False, "寫入後無法讀回,請稍後用預覽模式再確認"
                else:
                    ok = abs(got - ot.iso_ns(om)) <= tol
                    info = "" if ok else "寫入後讀回的修改時間仍不一致(雲端可能忽略了這次修改)"
            if ok:
                done += 1
            else:
                bad += 1
                print(f"[失敗] {c}  {info}")
                if bad >= 3 and done == 0:
                    sys.exit("連續失敗且沒有任何成功,先停止。常見原因:token 沒有 Files.ReadWrite 權限。")
        print(f"\n已修正並驗證 {done} 組,失敗 {bad} 組")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
