#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把「拍攝時間」寫進 OneDrive 上沒有 EXIF 拍攝日的照片(JPEG / PNG),上傳時保留雲端建立/修改時間。

每張的流程:取得項目 → 下載到本機備份(完整保留)→ exiftool 只寫 EXIF 日期(DateTimeOriginal、CreateDate、
OffsetTimeOriginal,不動影像資料)→ 驗證:影像像素和寫入前逐位元組相同、EXIF 讀得回來 →
用上傳工作階段覆寫雲端同一個項目(id 不變),同時指定原本的建立/修改時間 → 讀回核對大小與時間。
預設只預覽;--apply 才會真的寫入。登入同 onedrive_times.py(需要 Files.ReadWrite)。需要 exiftool 與 Pillow。

清單 CSV 欄位:路徑、建議建立時間(UTC,例如 2019-08-03T04:29:32Z)、依據(含「UTC+9」字樣的用 +9 時區,其餘 +8)。
EXIF 寫的是「當地時間」(建議時間 + 時區)並帶 OffsetTimeOriginal。

用法:
  python onedrive_write_exif.py 清單.csv --workdir 資料夾 --log 紀錄.csv [--apply] [--shard k/n] [--workers N] [--limit N]
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import onedrive_fix_times as ff  # noqa: E402
import onedrive_restore_container_time as rc  # noqa: E402
import onedrive_times as ot  # noqa: E402


def pixels(path):
    with Image.open(path) as im:
        im.load()
        return im.size, im.mode, hashlib.sha1(im.tobytes()).hexdigest()


def exif_date(path):
    out = subprocess.run(["exiftool", "-s3", "-DateTimeOriginal", str(path)], capture_output=True, text=True).stdout.strip()
    return out


def process(row, a, token, work):
    path, target, basis = row["路徑"], row["建議建立時間"], row.get("依據", "")
    off = 9 if "UTC+9" in basis else 8
    utc = datetime.strptime(target, "%Y-%m-%dT%H:%M:%SZ")
    local = (utc + timedelta(hours=off)).strftime("%Y:%m:%d %H:%M:%S")
    item = rc.retry(lambda: ff.get_item(path, token))
    if not item:
        raise RuntimeError("找不到檔案")
    c0, m0 = item["fileSystemInfo"]["createdDateTime"], item["fileSystemInfo"]["lastModifiedDateTime"]
    if not a.apply:
        return item["id"], c0, m0, item["size"], "預覽:會寫入 " + local
    ext = Path(path).suffix
    bak = work / "photo_backup" / f"{item['id']}{ext}"
    if not bak.exists():
        rc.download(item["id"], bak, item["size"], token)
    # 副檔名可能和實際格式不符(例如 .jpg 實際是 PNG):用檔案開頭的位元組判斷,暫存檔用真實副檔名,exiftool 才肯寫;雲端檔名不變
    head = bak.read_bytes()[:8]
    real = ".png" if head.startswith(b"\x89PNG") else ".jpg" if head.startswith(b"\xff\xd8") else ext
    tmp = work / "photo_tmp" / f"{item['id']}{real}"
    if exif_date(bak):
        return item["id"], c0, m0, item["size"], "略過:已有 EXIF 拍攝時間"
    tmp.write_bytes(bak.read_bytes())
    sign = "+" if off >= 0 else "-"
    tz = f"{sign}{abs(off):02d}:00"
    r = subprocess.run(["exiftool", "-m", "-overwrite_original", f"-DateTimeOriginal={local}", f"-CreateDate={local}",
                        f"-OffsetTimeOriginal={tz}", f"-OffsetTimeDigitized={tz}", str(tmp)], capture_output=True, text=True)
    if r.returncode != 0 or "1 image files updated" not in r.stdout:
        raise RuntimeError("exiftool 寫入失敗:" + (r.stdout + r.stderr).strip()[:100])
    if pixels(bak) != pixels(tmp):
        raise RuntimeError("影像像素不一致,不上傳")
    if exif_date(tmp) != local:
        raise RuntimeError("EXIF 讀回不符")
    size1 = tmp.stat().st_size
    rc.upload(item["id"], tmp, c0, m0, token)
    after = None
    for _ in range(4):
        after = ff.get_item(path, token)
        if after and after["size"] == size1:
            break
        import time
        time.sleep(3)
    if not after or after["size"] != size1:
        raise RuntimeError("上傳後讀回的大小不符")
    c1, m1 = after["fileSystemInfo"]["createdDateTime"], after["fileSystemInfo"]["lastModifiedDateTime"]
    if (c1, m1) != (c0, m0):
        ff.patch_times(item["id"], c0, m0, token)
        after = ff.get_item(path, token)
        c1, m1 = after["fileSystemInfo"]["createdDateTime"], after["fileSystemInfo"]["lastModifiedDateTime"]
    if (c1, m1) != (c0, m0):
        raise RuntimeError(f"雲端時間被改動:{c0},{m0} → {c1},{m1}")
    tmp.unlink(missing_ok=True)
    return item["id"], c0, m0, size1, "完成"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv")
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--log", required=True)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--shard", default="")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    token = ot.get_token()
    work = Path(a.workdir)
    (work / "photo_backup").mkdir(parents=True, exist_ok=True)
    (work / "photo_tmp").mkdir(parents=True, exist_ok=True)
    rows = list(csv.DictReader(open(a.csv, encoding="utf-8-sig")))
    done = set()
    if Path(a.log).exists():
        done = {x["路徑"] for x in csv.DictReader(open(a.log, encoding="utf-8-sig")) if x["結果"] in ("完成",) or x["結果"].startswith("略過")}
    rows = [r for r in rows if r["路徑"] not in done]
    if a.shard:
        k, n = (int(x) for x in a.shard.split("/"))
        rows = rows[k::n]
    if a.limit:
        rows = rows[:a.limit]
    new = not Path(a.log).exists()
    f = open(a.log, "a", newline="", encoding="utf-8-sig")
    w, lock, cnt = csv.writer(f), threading.Lock(), {"ok": 0, "bad": 0, "n": 0}
    if new:
        w.writerow(["路徑", "項目id", "雲端建立時間", "雲端修改時間", "新大小", "結果"])

    def job(r):
        try:
            iid, c, m, sz, res = process(r, a, token, work)
        except Exception as e:  # noqa: BLE001
            iid, c, m, sz, res = "", "", "", "", "失敗:" + str(e)[:150]
        with lock:
            w.writerow([r["路徑"], iid, c, m, sz, res])
            f.flush()
            cnt["bad" if res.startswith("失敗") else "ok"] += 1
            cnt["n"] += 1
            if res.startswith("失敗") or cnt["n"] % 100 == 0:
                print(f"[{cnt['n']}/{len(rows)}] {res[:70]} {r['路徑'][-36:]}", flush=True)

    with ThreadPoolExecutor(a.workers) as ex:
        list(ex.map(job, rows))
    print(f"\n成功/可處理 {cnt['ok']},失敗 {cnt['bad']}。紀錄:{a.log}")


if __name__ == "__main__":
    main()
