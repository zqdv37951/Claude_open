#!/usr/bin/env python3
"""唯讀:讀 OneDrive 影片的編碼、解析度、時長、位元率(只讀檔頭,不下載整支),找出「值得壓縮」的影片。
輸入是 onedrive_ledger.py 產生的總帳 CSV。會略過:已壓縮的 *_h265 檔、已有 _h265 成品的原檔、--exclude 的路徑關鍵字、小於 --min-size 的檔。
結果 CSV 可續跑(已有的路徑會跳過)。用法:
  python onedrive_probe_codecs.py 總帳.csv --out 編碼.csv [--min-size 10000000] [--exclude 關鍵字 ...] [--workers 6] [--shard k/n]
"""
import argparse, csv, json, os, re, subprocess, sys, threading, time, urllib.parse
from concurrent.futures import ThreadPoolExecutor
import onedrive_times as ot

VID = {".mp4", ".mov", ".3gp", ".avi", ".mkv", ".m4v", ".wmv", ".mts", ".mpg", ".flv"}


def candidates(ledger, min_size, excludes):
    rows = list(csv.DictReader(open(ledger, encoding="utf-8-sig")))
    vids = [r for r in rows if r["副檔名"].lower() in VID]
    done = set()
    for r in vids:
        d, f = os.path.split(r["路徑"]); m = re.match(r"(.*)_h265\.\w+$", f)
        if m: done.add((d, m.group(1)))
    out = []
    for r in vids:
        d, f = os.path.split(r["路徑"])
        if "_h265" in f or (d, os.path.splitext(f)[0]) in done: continue
        if any(k.lower() in r["路徑"].lower() for k in excludes): continue
        if int(r["大小"] or 0) < min_size: continue
        out.append(r)
    return out


def probe(r, token):
    for i in range(5):
        try:
            j = ot.graph_get(ot.GRAPH + "/me/drive/items/" + r["項目id"], token)
            url = j.get("@microsoft.graph.downloadUrl")
            if not url: return {"錯誤": "無下載連結"}
            p = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", url],
                               capture_output=True, text=True, timeout=180)
            d = json.loads(p.stdout or "{}")
            v = next((s for s in d.get("streams", []) if s.get("codec_type") == "video"), {})
            a = next((s for s in d.get("streams", []) if s.get("codec_type") == "audio"), {})
            fm = d.get("format", {})
            dur = float(fm.get("duration") or v.get("duration") or 0)
            return {"編碼": v.get("codec_name", ""), "寬": v.get("width", ""), "高": v.get("height", ""),
                    "時長秒": round(dur, 1), "總位元率kbps": round(int(fm.get("bit_rate") or 0) / 1000),
                    "音訊": a.get("codec_name", ""), "錯誤": "" if v else "讀不到影像串流"}
        except Exception as e:
            if i == 4: return {"錯誤": str(e)[:80]}
            time.sleep(2 ** i)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ledger"); ap.add_argument("--out", required=True)
    ap.add_argument("--min-size", type=int, default=10_000_000); ap.add_argument("--exclude", action="append", default=[])
    ap.add_argument("--workers", type=int, default=6); ap.add_argument("--shard", default="0/1")
    a = ap.parse_args()
    k, n = map(int, a.shard.split("/"))
    cand = [r for i, r in enumerate(candidates(a.ledger, a.min_size, a.exclude)) if i % n == k]
    have = set()
    if os.path.exists(a.out):
        have = {r["路徑"] for r in csv.DictReader(open(a.out, encoding="utf-8-sig"))}
    todo = [r for r in cand if r["路徑"] not in have]
    print(f"候選 {len(cand)} 支,已完成 {len(cand)-len(todo)},待讀 {len(todo)}", flush=True)
    token = ot.get_token(); lock = threading.Lock()
    fields = ["路徑", "大小", "編碼", "寬", "高", "時長秒", "總位元率kbps", "音訊", "錯誤"]
    new = not os.path.exists(a.out)
    fh = open(a.out, "a", newline="", encoding="utf-8-sig"); w = csv.DictWriter(fh, fieldnames=fields)
    if new: w.writeheader()
    cnt = [0]

    def work(r):
        res = probe(r, token); res.update({"路徑": r["路徑"], "大小": r["大小"]})
        with lock:
            w.writerow({f: res.get(f, "") for f in fields}); fh.flush(); cnt[0] += 1
            if cnt[0] % 25 == 0: print(f"  已讀 {cnt[0]}/{len(todo)}", flush=True)
    with ThreadPoolExecutor(a.workers) as ex: list(ex.map(work, todo))
    print("完成 →", a.out)


if __name__ == "__main__":
    main()
