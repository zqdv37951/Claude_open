#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""檢查 OneDrive 上影片「檔案內部」的拍攝時間(MP4/MOV 的 mvhd creation_time 與 Apple creationdate),
並和原檔比對。(唯讀;不下載整支影片,只用 HTTP Range 讀必要的幾個區塊)

為什麼要看檔案內部:雲端的「檔案修改/建立時間」可以用 onedrive_fix_times.py 修,
但影片內部的 creation_time 是檔案內容的一部分,複製、搬移都會跟著走;壓縮、轉檔卻常常把它洗掉。

做法:對每個 MP4/MOV,先逐層讀最上層 box 的 8~16 bytes 標頭找到 moov,再只讀 moov 區塊,
解析 mvhd(建立時間,自 1904-01-01 起算的秒數)與 moov/meta 裡的 com.apple.quicktime.creationdate。

判定(壓縮檔 vs 原檔,容許誤差預設 2 秒):
  一致          壓縮檔內部時間和原檔相同
  壓縮檔缺漏    壓縮檔的 mvhd 為 0(1904 年)或讀不到
  不一致        兩者都有時間但不同(壓縮檔常是壓縮當天)
  原檔缺漏      原檔本身就沒有內部時間,無法當依據

登入同 onedrive_times.py(環境變數 GRAPH_TOKEN,Files.Read 即可)。
用法:
  python onedrive_container_time.py 清單.csv --manifest 對照表.csv [--only 字串] [--csv 輸出.csv]
清單 CSV 就是 onedrive_times.py --csv 產生的檔案。
"""
from __future__ import annotations

import argparse
import csv
import re
import struct
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import onedrive_fix_times as ff  # noqa: E402
import onedrive_times as ot  # noqa: E402
import sync_times as st  # noqa: E402

EPOCH_1904 = datetime(1904, 1, 1, tzinfo=timezone.utc)
MAX_MOOV = 128 * 1024 * 1024


# ---------------------------------------------------------------- 讀取來源(可用 HTTP Range 或本機檔案)
class HttpRange:
    def __init__(self, url, size):
        self.url, self.size = url, size

    def read(self, off, n):
        if off >= self.size:
            return b""
        n = min(n, self.size - off)
        req = urllib.request.Request(self.url, headers={"Range": f"bytes={off}-{off + n - 1}"})
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.read()


class LocalFile:
    def __init__(self, path):
        self.path, self.size = path, Path(path).stat().st_size

    def read(self, off, n):
        with open(self.path, "rb") as f:
            f.seek(off)
            return f.read(n)


# ---------------------------------------------------------------- MP4 / MOV 解析
def find_moov(src):
    off = 0
    while off + 8 <= src.size:
        h = src.read(off, 16)
        if len(h) < 8:
            return None
        size, typ = struct.unpack(">I4s", h[:8])
        hdr = 8
        if size == 1 and len(h) >= 16:
            size, hdr = struct.unpack(">Q", h[8:16])[0], 16
        elif size == 0:
            size = src.size - off
        if size < hdr:
            return None
        if typ == b"moov":
            if size > MAX_MOOV:
                return None
            return src.read(off + hdr, size - hdr)
        off += size
    return None


def children(buf, start=0, end=None):
    end = len(buf) if end is None else end
    i = start
    while i + 8 <= end:
        size, typ = struct.unpack(">I4s", buf[i:i + 8])
        hdr = 8
        if size == 1 and i + 16 <= end:
            size, hdr = struct.unpack(">Q", buf[i + 8:i + 16])[0], 16
        elif size == 0:
            size = end - i
        if size < hdr or i + size > end:
            return
        yield typ, i + hdr, i + size
        i += size


def mac_time(secs):
    if not secs:
        return None  # 0 = 沒設定
    try:
        return EPOCH_1904 + timedelta(seconds=secs)
    except OverflowError:
        return None  # 損毀的時間值(超出可表示範圍)當作沒有


def parse_meta(moov, a, b):
    """解析 meta box 裡的 keys/ilst,回傳 {key名稱: 值}。meta 有「帶版本旗標」與「不帶」兩種寫法,自動判斷。"""
    known = {b"hdlr", b"keys", b"ilst", b"free", b"xml ", b"iloc", b"pitm"}
    start = a + 4 if any(t in known for t, _, _ in children(moov, a + 4, b)) else a
    keys, vals = [], {}
    for t2, a2, b2 in children(moov, start, b):
        if t2 == b"keys":
            n = struct.unpack(">I", moov[a2 + 4:a2 + 8])[0]
            p = a2 + 8
            for _ in range(n):
                ks = struct.unpack(">I", moov[p:p + 4])[0]
                keys.append(moov[p + 8:p + ks].decode("utf-8", "replace"))
                p += ks
        elif t2 == b"ilst":
            for t3, a3, b3 in children(moov, a2, b2):
                idx = struct.unpack(">I", t3)[0]
                for t4, a4, b4 in children(moov, a3, b3):
                    if t4 == b"data":
                        vals[idx] = moov[a4 + 8:b4].decode("utf-8", "replace")
    return {k: vals[i] for i, k in enumerate(keys, start=1) if i in vals}


def parse_moov(moov):
    """回傳 {'mvhd': datetime|None, 'apple': 字串|None, 'has_mvhd': bool}"""
    out = {"mvhd": None, "apple": None, "has_mvhd": False}
    metas = []
    for typ, a, b in children(moov):
        if typ == b"mvhd":
            out["has_mvhd"] = True
            ver = moov[a]
            if ver == 1 and b - a >= 12:
                out["mvhd"] = mac_time(struct.unpack(">Q", moov[a + 4:a + 12])[0])
            elif b - a >= 8:
                out["mvhd"] = mac_time(struct.unpack(">I", moov[a + 4:a + 8])[0])
        elif typ == b"meta":  # iPhone 等 QuickTime:moov/meta
            metas.append((a, b))
        elif typ == b"udta":  # ffmpeg 等:moov/udta/meta
            metas += [(a2, b2) for t2, a2, b2 in children(moov, a, b) if t2 == b"meta"]
    for a, b in metas:
        try:
            v = parse_meta(moov, a, b).get("com.apple.quicktime.creationdate")
        except (struct.error, IndexError):
            v = None
        if v:
            out["apple"] = v
    return out


def inspect(src):
    moov = find_moov(src)
    if moov is None:
        return None
    return parse_moov(moov)


# ---------------------------------------------------------------- OneDrive
def open_cloud(path, token):
    j = ff.get_item(path, token)
    if not j:
        return None, "讀取雲端項目失敗"
    base = f"{ot.GRAPH}/me/drive/items/{j['id']}/content"

    class NoRedir(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None

    try:
        urllib.request.build_opener(NoRedir).open(
            urllib.request.Request(base, headers={"Authorization": "Bearer " + ot.bearer(token), "Range": "bytes=0-0"}), timeout=60)
        return None, "沒有取得下載轉址"
    except urllib.error.HTTPError as e:
        loc = e.headers.get("Location")
        if e.code in (301, 302, 303, 307, 308) and loc:
            return HttpRange(loc, j["size"]), ""
        return None, f"HTTP {e.code}"


def fmt(v):
    return "-" if v is None else v.astimezone().strftime("%Y-%m-%d %H:%M:%S")


def compare(c, o, tol):
    if o is None or not o.get("mvhd"):
        return "原檔缺漏"
    if c is None or not c.get("mvhd"):
        return "壓縮檔缺漏"
    return "一致" if abs((c["mvhd"] - o["mvhd"]).total_seconds()) <= tol else "不一致"


def main():
    ap = argparse.ArgumentParser(description="檢查 OneDrive 影片內部 creation_time 並和原檔比對(唯讀)")
    ap.add_argument("csv", type=Path, help="onedrive_times.py --csv 產生的清單")
    ap.add_argument("--manifest", type=Path, action="append", default=[])
    ap.add_argument("--only", default="")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--tolerance", type=float, default=2.0)
    ap.add_argument("--strip-regex", default=st.DEFAULT_STRIP)
    ap.add_argument("--retry", type=Path, help="只重跑這份舊輸出 CSV 裡判定為「讀取失敗」或備註非空的壓縮檔")
    ap.add_argument("--out", type=Path, help="輸出 CSV")
    a = ap.parse_args()

    token = ot.get_token()
    strip_re = re.compile(a.strip_regex, re.IGNORECASE)
    paths = [r[0] for r in list(csv.reader(open(a.csv, encoding="utf-8-sig")))[1:] if r]
    pairs = [(c, cs) for c, cs in ff.find_pairs(paths, a.manifest, strip_re, a.only)
             if Path(c).suffix.lower() in (".mp4", ".mov", ".m4v")]
    if a.retry:
        redo = {r[0] for r in list(csv.reader(open(a.retry, encoding="utf-8-sig")))[1:]
                if r and (r[6].startswith("讀取失敗") or r[7] or (r[6] == "原檔缺漏" and r[3] == "-"))}
        pairs = [(c, cs) for c, cs in pairs if c in redo]
    if a.limit:
        pairs = pairs[:a.limit]
    cache, rows, counts = {}, [], {}

    def get(path):
        if path not in cache:
            for attempt in range(3):  # 暫時性失敗(限流、連線被重設)等一下再試
                src, why = open_cloud(path, token)
                try:
                    res = (inspect(src), "") if src else (None, why)
                except Exception as e:  # noqa: BLE001
                    res = (None, f"讀取失敗:{e}")
                if res[1] == "" or attempt == 2:
                    break
                time.sleep(5 * (attempt + 1))
            cache[path] = res
        return cache[path]

    for n, (c, cands) in enumerate(pairs, 1):
        if len(cands) != 1:
            res, ci, oi, why = "略過(" + ("找不到原檔" if not cands else "多個原檔") + ")", None, None, ""
        else:
            (ci, w1), (oi, w2) = get(c), get(cands[0])
            why = w1 or w2
            if why:
                res = "讀取失敗(請重跑)"
            else:
                res = compare(ci, oi, a.tolerance)
                if ci is None or oi is None:
                    res, why = "讀取失敗(請重跑)", "讀不到 moov(可能不是 MP4/MOV 容器)"
        counts[res] = counts.get(res, 0) + 1
        rows.append([c, cands[0] if len(cands) == 1 else "", fmt(ci and ci.get("mvhd")), fmt(oi and oi.get("mvhd")),
                     (ci or {}).get("apple") or "", (oi or {}).get("apple") or "", res, why])
        if res != "一致" or n % 25 == 0:
            print(f"[{n}/{len(pairs)}] {res}  {Path(c).name}  壓縮檔 {fmt(ci and ci.get('mvhd'))}  原檔 {fmt(oi and oi.get('mvhd'))}"
                  + (f"  ({why})" if why else ""), flush=True)
    print("\n---- 摘要 ----")
    for k, v in sorted(counts.items(), key=lambda x: -x[1]):
        print(f"{k}:{v}")
    if a.out:
        with open(a.out, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["壓縮檔", "原檔", "壓縮檔內部時間", "原檔內部時間", "壓縮檔 Apple 日期", "原檔 Apple 日期", "判定", "備註"])
            w.writerows(rows)
        print(f"CSV 已存到 {a.out}")


if __name__ == "__main__":
    main()
