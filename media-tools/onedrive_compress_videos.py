#!/usr/bin/env python3
"""把 OneDrive 上的影片壓成 H.265,成品放在原檔旁邊(原檔不動、不刪),並產出「原檔 ↔ 壓縮檔」對照表與品質比較。

每支的流程:取得原檔資訊(大小、建立/修改時間)→ 下載 → 記下原檔內部拍攝時間(creation_time、Apple creationdate)→
ffmpeg 壓成 libx265(預設 CRF 28、preset medium、yuv420p、hvc1、AAC)並用 -map_metadata 0 保留內部時間 →
核對成品(HEVC、時長相近、解析度相同、內部拍攝時間與原檔相同)→ 量 SSIM / PSNR(取前 20 秒,和原檔逐格比)→
以新檔上傳到原檔旁(檔名:<原檔主檔名>_h265.mp4,建立/修改時間設成和原檔相同)→ 讀回核對 → 寫入對照表。

原檔內部拍攝時間空、1904/1970 殘值、比現在晚、或落在搬移月份者,視為「不合理」:不編造,成品照原檔,並在對照表標明,讓使用者決定。
預設只預覽;--apply 才會真的壓縮與上傳。可續跑(對照表裡已「完成」「略過」「核對未過」的會跳過;核對未過者要人工看過再處理)、可 --shard 平行。

清單 CSV 需要欄位「路徑」(OneDrive 根目錄起算)。登入同 onedrive_times.py(需要 Files.ReadWrite)。需要 ffmpeg(含 libx265)與 ffprobe。

用法:
  python onedrive_compress_videos.py 清單.csv --workdir 資料夾 --log 對照表.csv [--apply] [--shard k/n] [--threads 2] [--limit N]
"""
import argparse
import csv
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import onedrive_fix_times as ff  # noqa: E402
import onedrive_restore_container_time as rc  # noqa: E402
import onedrive_times as ot  # noqa: E402

FIELDS = ["原檔路徑", "壓縮檔路徑", "原檔大小", "新檔大小", "縮小後比例", "原檔編碼", "原檔解析度", "時長(原)", "時長(新)",
          "位元率kbps(原)", "位元率kbps(新)", "SSIM(前20秒)", "PSNR_dB(前20秒)", "內部時間(原)", "內部時間(新)", "內部時間判定",
          "建立時間(原)", "建立時間(新)", "修改時間(原)", "修改時間(新)", "壓縮參數", "壓縮日期", "狀態", "備註"]


def tags(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def meta(path):
    """影片資訊:編碼、顯示解析度(含旋轉)、時長、位元率、內部拍攝時間。"""
    j = tags(path)
    v = next(s for s in j["streams"] if s.get("codec_type") == "video")
    w, h = int(v["width"]), int(v["height"])
    rot = 0
    for sd in v.get("side_data_list", []) or []:
        if "rotation" in sd:
            rot = int(sd["rotation"])
    rot = int(v.get("tags", {}).get("rotate", rot) or rot)
    if abs(rot) % 180 == 90:
        w, h = h, w
    ft = {k.lower(): val for k, val in j["format"].get("tags", {}).items()}
    # 時長以「影片串流」為準;容器標頭有時和串流不一致(例如標頭寫 77 秒、影片實際 507 秒)
    dur = float(v.get("duration") or j["format"].get("duration") or 0)
    try:  # 檔頭時長有時是錯的:再用「畫面數 ÷ 平均幀率」估一次,取較長者
        num, den = (v.get("avg_frame_rate") or "0/1").split("/")
        fps = float(num) / float(den) if float(den) else 0
        if fps > 0 and v.get("nb_frames"):
            dur = max(dur, int(v["nb_frames"]) / fps)
    except (ValueError, ZeroDivisionError):
        pass
    return {"codec": v["codec_name"], "w": w, "h": h, "dur": dur,
            "kbps": round(int(j["format"].get("bit_rate") or 0) / 1000), "ctime": ft.get("creation_time", ""),
            "apple": ft.get("com.apple.quicktime.creationdate", "")}


def parse_time(s):
    if not s:
        return None
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def reasonable(d):
    """內部拍攝時間是否合理:不是空值/紀元殘值、不比現在晚、不在搬移月份(2026-11 起)。"""
    if d is None:
        return False
    d = d.astimezone(timezone.utc)
    return 2000 <= d.year and d <= datetime.now(timezone.utc) and (d.year, d.month) < (2026, 11)


def ssim_psnr(orig, new, secs=20):
    """前 secs 秒,新舊逐格比較(兩邊都自動轉正、縮放到同一大小)。"""
    cmd = ["ffmpeg", "-nostdin", "-v", "info", "-t", str(secs), "-i", str(new), "-t", str(secs), "-i", str(orig), "-lavfi",
           "[0:v]setpts=PTS-STARTPTS,format=yuv420p[a];[1:v]setpts=PTS-STARTPTS,format=yuv420p[b];[b][a]scale2ref=flags=bicubic[b2][a2];"
           "[a2]split[a3][a4];[b2]split[b3][b4];[a3][b3]ssim;[a4][b4]psnr", "-f", "null", "-"]
    err = subprocess.run(cmd, capture_output=True, text=True).stderr
    s = re.search(r"SSIM .*?All:([0-9.]+)", err)
    p = re.search(r"PSNR .*?average:([0-9.]+|inf)", err)
    return (round(float(s.group(1)), 4) if s else ""), (round(float(p.group(1)), 2) if p and p.group(1) != "inf" else "")


def upload_new(parent_path, name, src, created, modified, token):
    full = (parent_path + "/" if parent_path else "") + name
    body = json.dumps({"item": {"@microsoft.graph.conflictBehavior": "fail",
                                "fileSystemInfo": {"createdDateTime": created, "lastModifiedDateTime": modified}}}).encode()

    def start():
        req = urllib.request.Request(f"{ot.GRAPH}/me/drive/root:/{urllib.parse.quote(full)}:/createUploadSession", data=body,
                                     method="POST", headers={"Authorization": "Bearer " + ot.bearer(token), "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode("utf-8"))["uploadUrl"]
    url = rc.retry(start)
    total = Path(src).stat().st_size
    with open(src, "rb") as f:
        off = 0
        while off < total:
            data = f.read(rc.CHUNK)
            hdr = {"Content-Length": str(len(data)), "Content-Range": f"bytes {off}-{off + len(data) - 1}/{total}"}

            def put():
                with urllib.request.urlopen(urllib.request.Request(url, data=data, method="PUT", headers=hdr), timeout=300) as r:
                    return r.status
            rc.retry(put)
            off += len(data)
    return full


def one(path, a, token):
    d, f = os.path.split(path)
    stem, ext = os.path.splitext(f)
    new_name = stem + "_h265.mp4"
    new_path = (d + "/" if d else "") + new_name
    row = {k: "" for k in FIELDS}
    row.update({"原檔路徑": path, "壓縮檔路徑": new_path, "壓縮日期": datetime.now().strftime("%Y-%m-%d")})
    item = rc.retry(lambda: ff.get_item(path, token))
    if not item:
        row.update({"狀態": "失敗", "備註": "找不到原檔"}); return row
    if rc.retry(lambda: ff.get_item(new_path, token)):
        row.update({"狀態": "略過", "備註": "壓縮檔已存在,不覆蓋"}); return row
    c0, m0 = item["fileSystemInfo"]["createdDateTime"], item["fileSystemInfo"]["lastModifiedDateTime"]
    row.update({"原檔大小": item["size"], "建立時間(原)": c0, "修改時間(原)": m0})
    params = f"H.265 libx265 CRF{a.crf} preset {a.preset} yuv420p hvc1; AAC 128k"
    row["壓縮參數"] = params
    if not a.apply:
        row.update({"狀態": "預覽", "備註": "會壓成 " + new_name}); return row
    work = Path(a.workdir)
    src = work / "in" / f"{item['id'][-12:]}{ext}"
    out = work / "out" / f"{item['id'][-12:]}_h265.mp4"
    src.parent.mkdir(parents=True, exist_ok=True); out.parent.mkdir(parents=True, exist_ok=True)
    try:
        rc.download(item["id"], src, item["size"], token)
        m0_ = meta(src)
        tt = parse_time(m0_["ctime"]); ap_ = parse_time(m0_["apple"])
        ok_time = reasonable(tt) or reasonable(ap_)
        row.update({"原檔編碼": m0_["codec"], "原檔解析度": f"{m0_['w']}x{m0_['h']}", "時長(原)": round(m0_["dur"], 1),
                    "位元率kbps(原)": m0_["kbps"], "內部時間(原)": m0_["ctime"] or m0_["apple"],
                    "內部時間判定": "合理" if ok_time else "空值或不合理(未編造,請使用者決定)"})
        if m0_["codec"] in ("hevc", "av1", "vp9"):
            row.update({"狀態": "略過", "備註": "原檔已是 " + m0_["codec"]}); return row
        cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(src), "-map", "0:v:0", "-map", "0:a?"] + (["-fps_mode", "passthrough"] if a.passthrough else []) + ["-c:v", "libx265",
               "-crf", str(a.crf), "-preset", a.preset, "-pix_fmt", "yuv420p", "-tag:v", "hvc1",
               "-x265-params", f"log-level=error:pools={a.threads}:frame-threads={min(a.threads, 2)}",
               "-c:a", "aac", "-b:a", "128k", "-map_metadata", "0", "-movflags", "+faststart+use_metadata_tags", str(out)]
        subprocess.run(cmd, check=True, capture_output=True)
        m1 = meta(out)
        problems = []
        if m1["codec"] != "hevc": problems.append("成品不是 HEVC")
        if abs(m1["dur"] - m0_["dur"]) > max(0.5, 0.01 * m0_["dur"]): problems.append(f"時長差 {m1['dur'] - m0_['dur']:.2f} 秒")
        if (m1["w"], m1["h"]) != (m0_["w"], m0_["h"]): problems.append(f"解析度 {m1['w']}x{m1['h']} 與原檔不同")
        if ok_time and parse_time(m1["ctime"]) != tt and tt is not None: problems.append("內部拍攝時間與原檔不同")
        if ap_ and parse_time(m1["apple"]) != ap_: problems.append("Apple 拍攝日期與原檔不同")
        row.update({"時長(新)": round(m1["dur"], 1), "位元率kbps(新)": m1["kbps"], "內部時間(新)": m1["ctime"] or m1["apple"],
                    "新檔大小": out.stat().st_size})
        row["縮小後比例"] = f"{100 * out.stat().st_size / item['size']:.0f}%"
        row["SSIM(前20秒)"], row["PSNR_dB(前20秒)"] = ssim_psnr(src, out)
        if problems:
            row.update({"狀態": "核對未過,未上傳", "備註": ";".join(problems)}); return row
        if out.stat().st_size >= item["size"]:
            row.update({"狀態": "略過", "備註": "壓縮後不比原檔小,未上傳"}); return row
        upload_new(d, new_name, out, c0, m0, token)
        after = rc.retry(lambda: ff.get_item(new_path, token))
        if not after or after["size"] != out.stat().st_size:
            row.update({"狀態": "失敗", "備註": "上傳後讀回大小不符"}); return row
        c1, m1_ = after["fileSystemInfo"]["createdDateTime"], after["fileSystemInfo"]["lastModifiedDateTime"]
        if (c1, m1_) != (c0, m0):
            ff.patch_times(after["id"], c0, m0, token)
            after = ff.get_item(new_path, token)
            c1, m1_ = after["fileSystemInfo"]["createdDateTime"], after["fileSystemInfo"]["lastModifiedDateTime"]
        row.update({"建立時間(新)": c1, "修改時間(新)": m1_, "狀態": "完成" if (c1, m1_) == (c0, m0) else "完成(檔案時間與原檔不同)"})
        return row
    except subprocess.CalledProcessError as e:
        row.update({"狀態": "失敗", "備註": "ffmpeg 失敗:" + (e.stderr or b"").decode("utf-8", "ignore")[-120:]}); return row
    except Exception as e:  # noqa: BLE001
        row.update({"狀態": "失敗", "備註": str(e)[:120]}); return row
    finally:
        src.unlink(missing_ok=True); out.unlink(missing_ok=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv"); ap.add_argument("--workdir", required=True); ap.add_argument("--log", required=True)
    ap.add_argument("--apply", action="store_true"); ap.add_argument("--shard", default="0/1")
    ap.add_argument("--crf", type=int, default=28); ap.add_argument("--preset", default="medium")
    ap.add_argument("--threads", type=int, default=2); ap.add_argument("--passthrough", action="store_true", help="保留原影片時間戳(用於時間戳不規則、被排成固定幀率後時長變長的影片)"); ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    k, n = map(int, a.shard.split("/"))
    rows = [r["路徑"] for r in csv.DictReader(open(a.csv, encoding="utf-8-sig"))]
    rows = [p for i, p in enumerate(rows) if i % n == k]
    done = set()
    if os.path.exists(a.log):
        done = {r["原檔路徑"] for r in csv.DictReader(open(a.log, encoding="utf-8-sig")) if r["狀態"].startswith(("完成", "略過", "核對未過"))}
    todo = [p for p in rows if p not in done]
    if a.limit: todo = todo[:a.limit]
    print(f"清單 {len(rows)} 支,已完成/略過 {len(rows) - len(todo)},這次處理 {len(todo)};{'實際壓縮' if a.apply else '預覽'}", flush=True)
    token = ot.get_token()
    new = not os.path.exists(a.log)
    fh = open(a.log, "a", newline="", encoding="utf-8-sig"); w = csv.DictWriter(fh, fieldnames=FIELDS)
    if new: w.writeheader()
    t0 = time.time()
    for i, p in enumerate(todo, 1):
        row = one(p, a, token)
        w.writerow(row); fh.flush()
        print(f"[{i}/{len(todo)}] {row['狀態']} {row['縮小後比例']} {row['備註'][:40]} | {p[-45:]} | 已 {int(time.time() - t0)} 秒", flush=True)
    print("完成 →", a.log)


if __name__ == "__main__":
    main()
