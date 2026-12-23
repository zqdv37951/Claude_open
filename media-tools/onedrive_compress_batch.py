#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""批次影片壓縮(H.265),給多個 session 平行分工用。
工作清單放在雲端:FromGoogleDrive/Drive整理紀錄/影片壓縮分工/job_<名稱>.json(內容是 [{"id": OneDrive 項目 id}, ...])。
用法:GRAPH_CLIENT_ID=<應用程式 id> python3 onedrive_compress_batch.py <名稱> [--crf 24]
登入先跑 onedrive_compress_sample.py login(憑證只存 ~/.cache/vj_ms.json,權限 600)。
每支流程:下載 → 壓縮(libx265 CRF、preset medium、10-bit、音訊與字幕直接複製、保留內部時間)→
核對(時長、音軌/字幕軌數、完整解碼無錯誤、比原檔小至少 10%)→ 通過才上傳到「原檔同一資料夾」,
檔名 = 原檔主檔名 + _h265 + 副檔名(mkv 保持 mkv,其他輸出 mp4);雲端建立/修改時間照原檔。
已是 HEVC、碼率低於 0.5 Mbps 的跳過;另外先「試壓」中段 60 秒,影像預估省不到 14% 就跳過(--trial-min 可調)。可續跑:重跑時已有結果的會跳過。原檔不動、不刪。結果表 結果_<名稱>.csv 上傳到工作清單同一資料夾。
"""
import sys, os, json, csv, time, subprocess, argparse, io, shutil, urllib.parse as up
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import onedrive_compress_sample as S
if os.environ.get("VJ_ODLIB"):  # 僅供本機已有 od_lib 時使用,不影響其他人
    sys.path.insert(0, os.getcwd()); import od_lib; S.tok = od_lib.token
B = S.B
JOBDIR = "FromGoogleDrive/Drive整理紀錄/影片壓縮分工"
HDR = ["原檔雲端id", "原檔名", "新檔名", "原路徑", "原大小", "新大小", "變化%", "CRF", "原時長", "新時長", "解碼錯誤數", "音軌數(原/新)", "字幕軌數(原/新)", "內部拍攝時間(原)", "內部拍攝時間(新)", "雲端建立時間=原檔", "試壓預估省%", "status", "備註", "新檔雲端id"]

def ntracks(m, t): return len([x for x in m["streams"] if x["codec_type"] == t])

def trial(src, od, wd, crf):
    """壓中段 60 秒的影像,回傳預估影像省下的比例(0~1);片長不足 150 秒回傳 None。"""
    if od < 150: return None
    seg, tri = os.path.join(wd, "trial_src.mkv"), os.path.join(wd, "trial_out.mkv")
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", str(od * 0.4), "-t", "60", "-i", src, "-map", "0:v:0", "-c:v", "copy", "-an", "-sn", seg], check=True)
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", seg, "-c:v", "libx265", "-crf", str(crf), "-preset", "medium", "-pix_fmt", "yuv420p10le", "-x265-params", "log-level=error", "-an", tri], check=True)
    est = 1 - os.path.getsize(tri) / os.path.getsize(seg)
    for q in (seg, tri):
        try: os.remove(q)
        except Exception: pass
    return est

def process(iid, crf, wd, trial_min):
    meta = S.req("GET", f"{B}/items/{iid}?select=name,size,parentReference,fileSystemInfo,@microsoft.graph.downloadUrl").json()
    name, size, par, fs = meta["name"], meta["size"], meta["parentReference"], meta["fileSystemInfo"]
    ppath = up.unquote(par.get("path", "")).split("root:", 1)[-1].lstrip("/")
    stem, ext = os.path.splitext(name); ext = ".mkv" if ext.lower() == ".mkv" else ".mp4"
    newname = stem + "_h265" + ext
    row = {k: "" for k in HDR}; row.update({"原檔雲端id": iid, "原檔名": name, "新檔名": newname, "原路徑": ppath + "/" + name, "原大小": size, "CRF": crf})
    src = os.path.join(wd, "src" + os.path.splitext(name)[1]); out = os.path.join(wd, "out" + ext)
    try:
        import requests
        with requests.get(meta["@microsoft.graph.downloadUrl"], stream=True, timeout=300) as r:
            r.raise_for_status(); f = open(src, "wb")
            for ch in r.iter_content(1 << 20): f.write(ch)
            f.close()
        if os.path.getsize(src) != size: raise RuntimeError("下載大小不符")
        pm = S.probe(src); od = float(pm["format"]["duration"]); v0 = [s for s in pm["streams"] if s["codec_type"] == "video"][0]
        mbps = size * 8 / od / 1e6; row["原時長"] = round(od, 1); row["內部拍攝時間(原)"] = pm["format"].get("tags", {}).get("creation_time", "")
        if v0["codec_name"] == "hevc": row["status"] = "skip:已是HEVC"; return row
        if mbps < 0.5: row["status"] = f"skip:碼率過低({mbps:.2f}Mbps)"; return row
        est = trial(src, od, wd, crf) if trial_min > 0 else None
        if est is not None:
            row["試壓預估省%"] = round(est * 100, 1)
            if est < trial_min: row["status"] = f"skip:試壓影像只省{est*100:.0f}%(低於{trial_min*100:.0f}%),保留原檔"; return row
        cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", src, "-map", "0", "-c:v", "libx265", "-crf", str(crf), "-preset", "medium",
               "-pix_fmt", "yuv420p10le", "-x265-params", "log-level=error", "-c:a", "copy", "-c:s", "copy", "-c:t", "copy", "-map_metadata", "0"]
        if ext == ".mp4": cmd += ["-tag:v", "hvc1"]
        subprocess.run(cmd + [out], check=True)
        nm = S.probe(out); nd = float(nm["format"]["duration"]); ns = os.path.getsize(out)
        ve = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", out, "-f", "null", "-"], capture_output=True, text=True)
        errs = len([l for l in ve.stderr.splitlines() if l.strip()])
        row.update({"新大小": ns, "變化%": round((ns / size - 1) * 100, 1), "新時長": round(nd, 1), "解碼錯誤數": errs,
                    "音軌數(原/新)": f"{ntracks(pm,'audio')}/{ntracks(nm,'audio')}", "字幕軌數(原/新)": f"{ntracks(pm,'subtitle')}/{ntracks(nm,'subtitle')}",
                    "內部拍攝時間(新)": nm["format"].get("tags", {}).get("creation_time", "")})
        bad = []
        if abs(nd - od) > 1.0: bad.append("時長不符")
        if errs: bad.append("解碼錯誤")
        if ntracks(pm, "audio") != ntracks(nm, "audio") or ntracks(pm, "subtitle") != ntracks(nm, "subtitle"): bad.append("音軌/字幕數不符")
        if bad: row["status"] = "bad"; row["備註"] = "、".join(bad); return row
        if ns >= size * 0.9: row["status"] = "skip:新檔沒小至少10%,保留原檔"; return row
        nid = S.upload(par["id"], newname, out, fs["createdDateTime"], fs["lastModifiedDateTime"])
        row["新檔雲端id"] = nid; row["雲端建立時間=原檔"] = "是"; row["status"] = "ok"
    except Exception as e:
        row["status"] = "error"; row["備註"] = str(e)[:150]
    finally:
        for p in (src, out):
            try: os.remove(p)
            except Exception: pass
    return row

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("job"); ap.add_argument("--crf", type=int, default=24); ap.add_argument("--trial-min", type=float, default=0.14, help="試壓影像預估省下比例低於此值就跳過(0 = 不試壓)"); a = ap.parse_args()
    job = S.req("GET", f"{B}/root:/{up.quote(JOBDIR + '/job_' + a.job + '.json')}:/content", allow_redirects=True).json()
    jd = S.req("GET", f"{B}/root:/{up.quote(JOBDIR)}").json()["id"]
    wd = os.path.expanduser(f"~/vjb/{a.job}"); os.makedirs(wd, exist_ok=True)
    rows = []; resf = os.path.join(wd, f"結果_{a.job}.csv")
    old = S.req("GET", f"{B}/root:/{up.quote(JOBDIR + '/結果_' + a.job + '.csv')}:/content", allow_redirects=True)  # 續跑:已有結果的跳過(error 會重做)
    if old.status_code == 200:
        rows = [r for r in csv.DictReader(io.StringIO(old.content.decode("utf-8-sig"))) if r["status"] != "error"]
    done = {r["原檔雲端id"] for r in rows}
    job = [it for it in job if it["id"] not in done]
    for k, it in enumerate(job, 1):
        row = process(it["id"], a.crf, wd, a.trial_min); rows.append(row)
        with open(resf, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f); w.writerow(HDR); [w.writerow([r[h] for h in HDR]) for r in rows]
        S.upload(jd, f"結果_{a.job}.csv", resf)
        print(k, "/", len(job), "(本次剩餘)", row["status"], row["原大小"], "->", row["新大小"], row["變化%"], flush=True)
    print("全部完成")

if __name__ == "__main__": main()
