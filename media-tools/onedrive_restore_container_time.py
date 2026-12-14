#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把原檔「影片內部的拍攝時間」補回壓縮檔,並保留雲端的建立/修改時間。

做法(每支檔案):
  1. 從原檔用 HTTP Range 讀內部時間(mvhd creation_time,以及有的話 Apple creationdate)。
  2. 下載壓縮檔到本機備份資料夾(完整保留,當作還原依據)。
  3. 用 ffmpeg 只重新封裝(-c copy,不重新編碼),寫入內部時間。
  4. 驗證:影片/音訊串流的封包數與時長不變、內部時間正確。
  5. 用「上傳工作階段」覆寫雲端同一個項目(id 不變、名稱不變),上傳時同時指定
     fileSystemInfo 的建立時間與修改時間(沿用壓縮檔目前的雲端時間)。
  6. 讀回雲端:先核對「建立時間」沒變,再核對修改時間、大小、內部時間;不符會補修並回報。

預設只預覽(不下載、不上傳)。--apply 才會真的寫入。
登入同 onedrive_times.py(需要 Files.ReadWrite)。清單 CSV 就是 onedrive_container_time.py --out 的輸出
(欄位:壓縮檔、原檔、判定)。只處理判定為「壓縮檔缺漏」的列。
可另加「指定內部時間」欄(ISO 格式,例如 2016-07-17T09:10:24+08:00):有填就直接用它,不讀原檔;
此時「壓縮檔」欄放要修改的那支檔案(可以是原檔本身)。

用法:
  python onedrive_restore_container_time.py 比對結果.csv --workdir 資料夾 [--apply] [--limit N] [--only 字串]
  平行:同一個 workdir 開多個程序,各給 --skip-done --shard k/n --log 不同檔名(例如 workdir/restore_log_apply_k.csv)。
"""
from __future__ import annotations

import argparse
import csv
import json
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import onedrive_container_time as oc  # noqa: E402
import onedrive_fix_times as ff  # noqa: E402
import onedrive_times as ot  # noqa: E402

CHUNK = 320 * 1024 * 32  # 10 MiB,必須是 320 KiB 的倍數


def retry(fn, tries=4):
    last = None
    for i in range(tries):
        try:
            return fn()
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
            if isinstance(e, urllib.error.HTTPError) and e.code not in (429, 500, 502, 503, 504):
                raise
            last = e
            time.sleep(2 * (i + 1))
    raise last


def download(item_id, dest, size, token):
    class NoRedir(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None

    def go():
        try:
            urllib.request.build_opener(NoRedir).open(urllib.request.Request(
                f"{ot.GRAPH}/me/drive/items/{item_id}/content",
                headers={"Authorization": "Bearer " + ot.bearer(token)}), timeout=60)
            raise RuntimeError("沒有取得下載轉址")
        except urllib.error.HTTPError as e:
            loc = e.headers.get("Location")
            if e.code not in (301, 302, 303, 307, 308) or not loc:
                raise
        with urllib.request.urlopen(loc, timeout=120) as r, open(dest, "wb") as f:
            shutil.copyfileobj(r, f, 1 << 20)
        if Path(dest).stat().st_size != size:
            raise OSError("下載大小不符")
    retry(go)


def probe(path):
    """串流種類、編碼、封包數、時長(秒)。"""
    out = subprocess.run(["ffprobe", "-v", "error", "-count_packets", "-show_entries",
                          "stream=codec_type,codec_name,nb_read_packets,duration:format=duration",
                          "-of", "json", str(path)], capture_output=True, text=True, check=True).stdout
    j = json.loads(out)
    st_ = sorted((s.get("codec_type", ""), s.get("codec_name", ""), s.get("nb_read_packets", "")) for s in j["streams"])
    return st_, float(j["format"].get("duration") or 0)


def remux(src, dst, mvhd, apple):
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(src), "-map", "0", "-c", "copy",
           "-map_metadata", "0", "-metadata", "creation_time=" + mvhd.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000000Z")]
    if apple:
        cmd += ["-movflags", "use_metadata_tags", "-metadata", "com.apple.quicktime.creationdate=" + apple]
    subprocess.run(cmd + [str(dst)], check=True, capture_output=True)


def upload(item_id, path, created, modified, token):
    body = json.dumps({"item": {"@microsoft.graph.conflictBehavior": "replace",
                                "fileSystemInfo": {"createdDateTime": created, "lastModifiedDateTime": modified}}}).encode()

    def start():
        req = urllib.request.Request(f"{ot.GRAPH}/me/drive/items/{item_id}/createUploadSession", data=body, method="POST",
                                     headers={"Authorization": "Bearer " + ot.bearer(token), "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode("utf-8"))["uploadUrl"]
    url = retry(start)
    total = Path(path).stat().st_size
    with open(path, "rb") as f:
        off = 0
        while off < total:
            data = f.read(CHUNK)
            hdr = {"Content-Length": str(len(data)), "Content-Range": f"bytes {off}-{off + len(data) - 1}/{total}"}

            def put():
                req = urllib.request.Request(url, data=data, method="PUT", headers=hdr)
                with urllib.request.urlopen(req, timeout=300) as r:
                    return r.status
            retry(put)
            off += len(data)


def short(s):
    return (s or "")[:19]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv")
    ap.add_argument("--workdir", required=True, help="本機工作資料夾;備份在其下的 backup/")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--only", default="")
    ap.add_argument("--log", default="", help="結果紀錄 CSV(預設放在 workdir)")
    ap.add_argument("--shard", default="", help="平行處理:k/n(例如 0/4),只處理第 k 份;各份互不重疊")
    ap.add_argument("--skip-done", action="store_true", help="略過 workdir 內各份紀錄裡已「完成」的檔案")
    a = ap.parse_args()

    token = ot.get_token()
    work = Path(a.workdir)
    (work / "backup").mkdir(parents=True, exist_ok=True)
    (work / "tmp").mkdir(parents=True, exist_ok=True)
    rows = [r for r in csv.DictReader(open(a.csv, encoding="utf-8-sig")) if r.get("判定") == "壓縮檔缺漏"]
    if a.only:
        rows = [r for r in rows if a.only in r["壓縮檔"]]
    if a.skip_done:
        done = set()
        for lp in work.glob("restore_log_apply*.csv"):
            done |= {x["壓縮檔"] for x in csv.DictReader(open(lp, encoding="utf-8-sig")) if x["結果"] == "完成"}
        rows = [r for r in rows if r["壓縮檔"] not in done]
    if a.shard:
        k, n_ = (int(x) for x in a.shard.split("/"))
        rows = rows[k::n_]
    if a.limit:
        rows = rows[:a.limit]
    logp = Path(a.log) if a.log else work / ("restore_log_apply.csv" if a.apply else "restore_log_preview.csv")
    new = not logp.exists()
    logf = open(logp, "a", newline="", encoding="utf-8-sig")
    lw = csv.writer(logf)
    if new:
        lw.writerow(["壓縮檔", "項目id", "原內部時間", "原Apple日期", "舊大小", "新大小", "雲端建立時間(前)", "雲端建立時間(後)",
                     "雲端修改時間(前)", "雲端修改時間(後)", "結果"])
    ok = bad = 0
    for n, r in enumerate(rows, 1):
        path, opath = r["壓縮檔"], r["原檔"]
        res, item, o_info, size0, c0, m0, c1, m1, size1 = "", "", None, "", "", "", "", "", ""
        try:
            item = ff.get_item(path, token)
            if not item:
                raise RuntimeError("找不到壓縮檔")
            ov = (r.get("指定內部時間") or "").strip()
            if ov:  # 指定時間(例如沿用檔名日期):取代「讀原檔」,Apple 日期只在該檔本來就有時一併改
                dt = datetime.fromisoformat(ov)
                tsrc, _ = oc.open_cloud(path, token)
                cur = oc.inspect(tsrc) if tsrc else None
                o_info = {"mvhd": dt, "apple": dt.strftime("%Y-%m-%dT%H:%M:%S%z") if cur and cur.get("apple") else None}
            else:
                osrc, why = oc.open_cloud(opath, token)
                o_info = oc.inspect(osrc) if osrc else None
            if not o_info or not o_info.get("mvhd"):
                raise RuntimeError("原檔讀不到內部時間")
            size0 = item["size"]
            c0, m0 = item["fileSystemInfo"]["createdDateTime"], item["fileSystemInfo"]["lastModifiedDateTime"]
            if not a.apply:
                res = "預覽:可處理"
            else:
                ext = Path(path).suffix
                bak = work / "backup" / f"{item['id']}{ext}"
                tmp = work / "tmp" / f"{item['id']}{ext}"
                if not bak.exists():
                    download(item["id"], bak, size0, token)
                remux(bak, tmp, o_info["mvhd"], o_info["apple"])
                p0, p1 = probe(bak), probe(tmp)
                if p0[0] != p1[0] or abs(p0[1] - p1[1]) > 0.05:
                    raise RuntimeError(f"封裝後串流不一致 {p0} vs {p1}")
                chk = oc.inspect(oc.LocalFile(str(tmp)))
                if not chk or not chk["mvhd"] or abs((chk["mvhd"] - o_info["mvhd"]).total_seconds()) > 1:
                    raise RuntimeError("本機成品的內部時間不對")
                if o_info["apple"] and chk["apple"] != o_info["apple"]:
                    raise RuntimeError("本機成品的 Apple 日期不對")
                size1 = tmp.stat().st_size
                upload(item["id"], tmp, c0, m0, token)
                time.sleep(1)
                after = None
                for _ in range(4):  # 讀回
                    after = ff.get_item(path, token)
                    if after and after["size"] == size1:
                        break
                    time.sleep(3)
                if not after or after["size"] != size1:
                    raise RuntimeError("上傳後讀回的大小不符")
                c1, m1 = after["fileSystemInfo"]["createdDateTime"], after["fileSystemInfo"]["lastModifiedDateTime"]
                if (c1 != c0 or m1 != m0):  # 先保建立時間,再修修改時間
                    ff.patch_times(item["id"], c0, m0, token)
                    after = ff.get_item(path, token)
                    c1, m1 = after["fileSystemInfo"]["createdDateTime"], after["fileSystemInfo"]["lastModifiedDateTime"]
                if c1 != c0:
                    raise RuntimeError(f"建立時間被改了:{c0} → {c1}")
                if m1 != m0:
                    raise RuntimeError(f"修改時間被改了:{m0} → {m1}")
                src2, _ = oc.open_cloud(path, token)
                cl = oc.inspect(src2) if src2 else None
                if not cl or not cl["mvhd"] or abs((cl["mvhd"] - o_info["mvhd"]).total_seconds()) > 1:
                    raise RuntimeError("雲端讀回的內部時間不對")
                res = "完成"
                tmp.unlink(missing_ok=True)
            ok += 1
        except Exception as e:  # noqa: BLE001
            res = "失敗:" + str(e)[:200]
            bad += 1
        lw.writerow([path, item["id"] if item else "", o_info["mvhd"].strftime("%Y-%m-%d %H:%M:%S%z") if o_info and o_info.get("mvhd") else "",
                     (o_info or {}).get("apple") or "", size0, size1, c0, c1, m0, m1, res])
        logf.flush()
        print(f"[{n}/{len(rows)}] {res[:60]:60s} {path[-60:]}", flush=True)
    print(f"\n成功/可處理 {ok},失敗 {bad}。紀錄:{logp}")


if __name__ == "__main__":
    main()
