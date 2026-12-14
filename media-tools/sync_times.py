#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把「原檔」的時間複製給「壓縮後的檔案」。

配對方式:去掉副檔名,再去掉常見的壓縮後綴(例如 _compressed、_h265、_1080p),
比對檔名主體,不分大小寫,副檔名可以不同(.mov 壓成 .mp4 也能配對)。

只會修改「壓縮檔」,絕對不會改原檔。預設只預覽(dry-run),加 --apply 才會真的寫入。

兩種用法:
  1) 原檔和壓縮檔在不同資料夾:
       python sync_times.py 原檔資料夾 --compressed-dir 壓縮檔資料夾
  2) 壓縮檔和原檔放在同一個資料夾(壓縮檔檔名帶有後綴):
       python sync_times.py 資料夾

會處理的時間:
  - 修改時間、存取時間:所有系統都支援。
  - 建立時間:Windows 與 macOS 可設定;Linux 無法設定,會在結果標示。
  - --container:影片容器內的 creation_time(需要 ffmpeg、ffprobe)。
  - --exif:照片的 DateTimeOriginal、CreateDate、ModifyDate(需要 exiftool)。

每次寫入後都會重新讀取檢查,不一致會明確列出,不會默默當作成功。
"""
from __future__ import annotations

import argparse
import csv
import os
import re
import shutil
import subprocess
import sys
import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path

VIDEO = {".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm", ".mts", ".m2ts", ".3gp", ".wmv", ".flv"}
PHOTO = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp", ".tif", ".tiff", ".bmp", ".gif", ".dng"}
MEDIA = VIDEO | PHOTO

# 會被當成「壓縮後綴」的字樣。可以用 --strip-regex 換成自己的。
DEFAULT_STRIP = (
    r"[ _.\-]*(compressed|compress|comp|small|min|lite|h264|h265|hevc|x264|x265|av1|crf\d+|"
    r"壓縮後|壓縮|压缩|\d{3,4}p)$"
)


# ---------------------------------------------------------------- 時間讀取與寫入
def birth_ns(st: os.stat_result):
    """建立時間(奈秒)。Linux 讀不到時回傳 None。"""
    b = getattr(st, "st_birthtime_ns", None)
    if b is not None:
        return b
    b = getattr(st, "st_birthtime", None)
    if b is not None:
        return int(b * 1e9)
    if sys.platform == "win32":
        return st.st_ctime_ns  # Windows 上 st_ctime 就是建立時間
    return None


def fmt(ns):
    if ns is None:
        return "-"
    return datetime.fromtimestamp(ns / 1e9).strftime("%Y-%m-%d %H:%M:%S")


def set_windows_creation(path: Path, ns: int) -> None:
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    k32.SetFileTime.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.FILETIME),
                                ctypes.POINTER(wintypes.FILETIME), ctypes.POINTER(wintypes.FILETIME)]
    k32.SetFileTime.restype = wintypes.BOOL
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    invalid = ctypes.c_void_p(-1).value
    # 0x100 = FILE_WRITE_ATTRIBUTES, 7 = 共用讀寫刪除, 3 = OPEN_EXISTING, 0x02000000 = BACKUP_SEMANTICS
    h = k32.CreateFileW(str(path), 0x100, 7, None, 3, 0x02000000, None)
    if not h or h == invalid:
        raise OSError(ctypes.get_last_error(), "CreateFileW 失敗")
    try:
        v = ns // 100 + 116444736000000000  # 1601 年起算、單位 100 奈秒
        ft = wintypes.FILETIME(v & 0xFFFFFFFF, v >> 32)
        if not k32.SetFileTime(h, ctypes.byref(ft), None, None):
            raise OSError(ctypes.get_last_error(), "SetFileTime 失敗")
    finally:
        k32.CloseHandle(h)


def apply_fs_times(comp: Path, o_mtime, o_atime, o_birth):
    """寫入修改、存取、建立時間。回傳備註清單。"""
    notes = []
    if sys.platform not in ("win32", "darwin"):
        notes.append("Linux 無法設定建立時間,只設定了修改與存取時間")
    elif o_birth is None:
        notes.append("讀不到原檔的建立時間,只設定了修改與存取時間")
    elif sys.platform == "win32":
        set_windows_creation(comp, o_birth)
    elif sys.platform == "darwin":
        # macOS:把修改時間設成比目前建立時間更早,建立時間會跟著被拉早
        os.utime(comp, ns=(o_birth, o_birth))
    os.utime(comp, ns=(o_atime, o_mtime))
    return notes


def check_fs(comp: Path, o_mtime, o_birth, tol_ns):
    st = comp.stat()
    m_ok = abs(st.st_mtime_ns - o_mtime) <= tol_ns
    b = birth_ns(st)
    b_ok = None if (o_birth is None or b is None or (sys.platform not in ("win32", "darwin"))) \
        else abs(b - o_birth) <= tol_ns
    return m_ok, b_ok


# ---------------------------------------------------------------- 配對
def make_key(path: Path, strip_re):
    s = path.stem.lower().strip()
    while True:
        n = strip_re.sub("", s).strip()
        if n == s or not n:
            break
        s = n
    return s


def pair_key(path: Path, strip_re):
    """配對用的鍵:在 make_key 之後再去掉結尾的底線、空白、句點、橫線(例如 CIMG2498_ 對 CIMG2498__h265)。"""
    return make_key(path, strip_re).strip(" _.-") or make_key(path, strip_re)


def list_media(root: Path):
    out = []
    for p in root.rglob("*"):
        if p.is_file() and p.suffix.lower() in MEDIA and not p.name.startswith("."):
            out.append(p)
    return sorted(out)


def pair_files(originals, compressed, o_root, c_root, strip_re):
    idx = defaultdict(list)
    for o in originals:
        idx[pair_key(o, strip_re)].append(o)
    pairs, unpaired, ambiguous = [], [], []
    for c in compressed:
        cands = [o for o in idx.get(pair_key(c, strip_re), []) if o != c]
        if len(cands) > 1:  # 同名很多個:優先選相對路徑相同的
            rel = c.relative_to(c_root).parent
            same = [o for o in cands if o.relative_to(o_root).parent == rel]
            cands = same if len(same) == 1 else cands
        if len(cands) == 1:
            pairs.append((c, cands[0]))
        elif not cands:
            unpaired.append(c)
        else:
            ambiguous.append((c, cands))
    return pairs, unpaired, ambiguous


# ---------------------------------------------------------------- 影片容器與 EXIF
def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True)


def container_creation_time(path: Path):
    r = run(["ffprobe", "-v", "error", "-show_entries", "format_tags=creation_time", "-of", "json", str(path)])
    if r.returncode != 0:
        return None
    try:
        tags = json.loads(r.stdout or "{}").get("format", {}).get("tags", {})
    except json.JSONDecodeError:
        return None
    for k, v in tags.items():
        if k.lower() == "creation_time":
            return v
    return None


def parse_iso(s):
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        return None


def same_container_time(a, b):
    if a == b:
        return True
    pa, pb = parse_iso(a or ""), parse_iso(b or "")
    return bool(pa and pb and abs((pa - pb).total_seconds()) < 1)


def fix_container(comp: Path, o_time):
    """用 stream copy(不重新編碼)重新封裝,寫入原檔的 creation_time。"""
    tmp = comp.with_name(comp.stem + ".tt_tmp" + comp.suffix)
    r = run(["ffmpeg", "-y", "-v", "error", "-i", str(comp), "-map", "0", "-c", "copy",
             "-map_metadata", "0", "-metadata", f"creation_time={o_time}", str(tmp)])
    if r.returncode != 0 or not tmp.exists() or tmp.stat().st_size == 0:
        tmp.unlink(missing_ok=True)
        return False, (r.stderr.strip().splitlines() or ["ffmpeg 失敗"])[-1]
    os.replace(tmp, comp)
    return True, ""


def exif_date(path: Path):
    r = run(["exiftool", "-s3", "-DateTimeOriginal", str(path)])
    return r.stdout.strip() if r.returncode == 0 else ""


def fix_exif(comp: Path, orig: Path):
    r = run(["exiftool", "-overwrite_original", "-P", "-TagsFromFile", str(orig),
             "-DateTimeOriginal", "-CreateDate", "-ModifyDate", str(comp)])
    return r.returncode == 0, r.stderr.strip()


# ---------------------------------------------------------------- 主程式
def main():
    ap = argparse.ArgumentParser(description="把原檔的時間複製給壓縮後的檔案(只改壓縮檔)")
    ap.add_argument("original_dir", type=Path, help="原檔資料夾(沒有指定 --compressed-dir 時,壓縮檔也在這裡)")
    ap.add_argument("--compressed-dir", type=Path, help="壓縮檔資料夾")
    ap.add_argument("--apply", action="store_true", help="真的寫入(預設只預覽)")
    ap.add_argument("--container", action="store_true", help="同時修正影片容器內的 creation_time(需要 ffmpeg)")
    ap.add_argument("--exif", action="store_true", help="同時複製照片的 EXIF 拍攝日期(需要 exiftool)")
    ap.add_argument("--strip-regex", default=DEFAULT_STRIP, help="要從檔名去掉的壓縮後綴(正規表示式)")
    ap.add_argument("--tolerance", type=float, default=2.0, help="允許的時間誤差(秒),預設 2(相容 exFAT/FAT)")
    ap.add_argument("--report", type=Path, help="把每一組的處理結果存成 CSV(含寫入前的時間,可用來還原)")
    a = ap.parse_args()

    if not a.original_dir.is_dir():
        sys.exit(f"找不到資料夾:{a.original_dir}")
    if a.compressed_dir and not a.compressed_dir.is_dir():
        sys.exit(f"找不到資料夾:{a.compressed_dir}")
    if a.container and not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        sys.exit("--container 需要 ffmpeg 和 ffprobe,但找不到。")
    if a.exif and not shutil.which("exiftool"):
        sys.exit("--exif 需要 exiftool,但找不到。")

    strip_re = re.compile(a.strip_regex, re.IGNORECASE)
    o_root = a.original_dir.resolve()
    if a.compressed_dir:
        c_root = a.compressed_dir.resolve()
        all_o = list_media(o_root)
        compressed = list_media(c_root)
        cset = set(compressed)
        originals = [p for p in all_o if p not in cset]
    else:
        c_root = o_root
        every = list_media(o_root)
        compressed = [p for p in every if make_key(p, strip_re) != p.stem.lower().strip()]
        cset = set(compressed)
        originals = [p for p in every if p not in cset]

    pairs, unpaired, ambiguous = pair_files(originals, compressed, o_root, c_root, strip_re)
    tol_ns = int(a.tolerance * 1e9)
    mode = "寫入模式" if a.apply else "預覽模式(不會改任何檔案,加 --apply 才會寫入)"
    print(f"{mode}\n原檔 {len(originals)} 個,壓縮檔 {len(compressed)} 個,配對成功 {len(pairs)} 組\n")

    rows, bad, changed, already = [], 0, 0, 0
    for comp, orig in pairs:
        so, sc = orig.stat(), comp.stat()
        o_m, o_a, o_b = so.st_mtime_ns, so.st_atime_ns, birth_ns(so)
        c_m, c_b = sc.st_mtime_ns, birth_ns(sc)
        m_same = abs(c_m - o_m) <= tol_ns
        b_same = True if (o_b is None or c_b is None or sys.platform not in ("win32", "darwin")) \
            else abs(c_b - o_b) <= tol_ns
        status, extra = [], []

        cont_diff = None
        if a.container and comp.suffix.lower() in VIDEO and orig.suffix.lower() in VIDEO:
            ot, ct = container_creation_time(orig), container_creation_time(comp)
            if ot and not same_container_time(ot, ct):
                cont_diff = (ot, ct)
        exif_diff = False
        if a.exif and comp.suffix.lower() in PHOTO and orig.suffix.lower() in PHOTO:
            od = exif_date(orig)
            exif_diff = bool(od) and od != exif_date(comp)

        needs = (not m_same) or (not b_same) or cont_diff or exif_diff
        label = f"{orig.name}  ->  {comp.name}"
        if not needs:
            already += 1
            print(f"[已一致] {label}")
            rows.append([str(comp), str(orig), fmt(c_m), fmt(o_m), "已一致"])
            continue

        print(f"[需修正] {label}")
        print(f"    修改時間  壓縮檔 {fmt(c_m)}  原檔 {fmt(o_m)}")
        if o_b is not None and sys.platform in ("win32", "darwin"):
            print(f"    建立時間  壓縮檔 {fmt(c_b)}  原檔 {fmt(o_b)}")
        if cont_diff:
            print(f"    容器 creation_time  壓縮檔 {cont_diff[1]}  原檔 {cont_diff[0]}")
        if exif_diff:
            print("    EXIF 拍攝日期不同")

        if not a.apply:
            rows.append([str(comp), str(orig), fmt(c_m), fmt(o_m), "預覽"])
            continue

        try:
            if cont_diff:
                ok, err = fix_container(comp, cont_diff[0])
                if not ok:
                    status.append(f"容器修正失敗:{err}")
            if exif_diff:
                ok, err = fix_exif(comp, orig)
                if not ok:
                    status.append(f"EXIF 修正失敗:{err}")
            extra += apply_fs_times(comp, o_m, o_a, o_b)  # 最後才改檔案系統時間(前面的重新封裝會重設它)
            m_ok, b_ok = check_fs(comp, o_m, o_b, tol_ns)
            if not m_ok:
                status.append("修改時間寫入後仍不一致")
            if b_ok is False:
                status.append("建立時間寫入後仍不一致")
            if a.container and cont_diff and not same_container_time(container_creation_time(comp), cont_diff[0]):
                status.append("容器 creation_time 寫入後仍不一致")
        except Exception as e:  # noqa: BLE001
            status.append(f"例外:{e}")
        if status:
            bad += 1
            print("    失敗:" + ";".join(status))
        else:
            changed += 1
            print("    已修正並驗證" + (("(" + ";".join(extra) + ")") if extra else ""))
        rows.append([str(comp), str(orig), fmt(c_m), fmt(o_m), "失敗:" + ";".join(status) if status else "已修正"])

    print("\n---- 摘要 ----")
    print(f"已一致 {already} 組" + (f"、已修正 {changed} 組、失敗 {bad} 組" if a.apply else f"、需修正 {len(pairs) - already} 組"))
    if unpaired:
        print(f"\n找不到原檔的壓縮檔 {len(unpaired)} 個(沒有動它們):")
        for c in unpaired[:30]:
            print("   ", c)
        if len(unpaired) > 30:
            print(f"    ...另有 {len(unpaired) - 30} 個")
    if ambiguous:
        print(f"\n有多個原檔符合、無法判斷的壓縮檔 {len(ambiguous)} 個(沒有動它們):")
        for c, cs in ambiguous[:30]:
            print("   ", c, "<-", ", ".join(x.name for x in cs))
    if a.report:
        with open(a.report, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["壓縮檔", "原檔", "寫入前壓縮檔修改時間", "原檔修改時間", "結果"])
            w.writerows(rows)
        print(f"\n報告已存到 {a.report}")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
