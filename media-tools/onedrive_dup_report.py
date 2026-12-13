#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""依總帳(onedrive_ledger.py 的 CSV)找出「內容完全相同」的檔案(sha1,沒有 sha1 的用 quickXor),
產生單檔 HTML 讓人比較:每組顯示縮圖(取自 OneDrive 縮圖,直接嵌進 HTML)、路徑、大小與各種時間。
只讀,不動雲端任何東西;縮圖要 Files.Read 登入(同 onedrive_times.py),加 --no-thumbs 可略過。

用法:
  python onedrive_dup_report.py 總帳.csv --out 重複檔案.html [--no-thumbs] [--workers 4]
"""
from __future__ import annotations

import argparse
import base64
import csv
import html
import sys
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import onedrive_times as ot  # noqa: E402

THUMB_EXT = {".jpg", ".jpeg", ".png", ".heic", ".webp", ".gif", ".mp4", ".mov", ".3gp"}


def thumb(item_id, token):
    try:
        j = ot.graph_get(f"{ot.GRAPH}/me/drive/items/{item_id}/thumbnails?select=medium", token)
        url = ((j.get("value") or [{}])[0].get("medium") or {}).get("url")
        if not url:
            return ""
        with urllib.request.urlopen(url, timeout=60) as r:
            return "data:image/jpeg;base64," + base64.b64encode(r.read()).decode()
    except BaseException:  # noqa: BLE001
        return ""


def human(n):
    n = float(n or 0)
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024 or u == "GB":
            return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1024


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv")
    ap.add_argument("--out", required=True)
    ap.add_argument("--no-thumbs", action="store_true")
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    rows = list(csv.DictReader(open(a.csv, encoding="utf-8-sig")))
    by = defaultdict(list)
    for r in rows:
        key = r["sha1"] or r["quickXor"]
        if key:
            by[(r["sha1"] and "sha1" or "quickXor", key, r["大小"])].append(r)
    groups = [v for v in by.values() if len(v) > 1]
    groups.sort(key=lambda v: (-int(v[0]["大小"] or 0) * (len(v) - 1), v[0]["路徑"]))
    thumbs = {}
    if not a.no_thumbs:
        token = ot.get_token()
        items = [r for g in groups for r in g if r["副檔名"] in THUMB_EXT and r["項目id"] and int(r["大小"] or 0) > 0]
        with ThreadPoolExecutor(a.workers) as ex:
            for r, t in zip(items, ex.map(lambda r: thumb(r["項目id"], token), items)):
                thumbs[r["項目id"]] = t
    e = html.escape
    waste = sum(int(g[0]["大小"] or 0) * (len(g) - 1) for g in groups)
    cards = []
    for i, g in enumerate(groups, 1):
        size = int(g[0]["大小"] or 0)
        names = {r["路徑"].rsplit("/", 1)[-1] for r in g}
        folders = {r["路徑"].rsplit("/", 1)[0] for r in g}
        badges = [f"{len(g)} 份", human(size)]
        if size == 0:
            badges.append("0 byte")
        badges.append("同檔名" if len(names) == 1 else "檔名不同")
        badges.append("同資料夾" if len(folders) == 1 else "不同資料夾")
        trs = []
        for r in g:
            t = thumbs.get(r["項目id"], "")
            img = f'<img src="{t}" alt="">' if t else '<div class="nothumb">無縮圖</div>'
            d, n = r["路徑"].rsplit("/", 1) if "/" in r["路徑"] else ("", r["路徑"])
            trs.append(f'<div class="row">{img}<div class="info"><div class="name">{e(n)}</div><div class="dir">{e(d)}</div>'
                       f'<div class="meta">建立 {e(r["雲端建立時間"][:19])} · 修改 {e(r["雲端修改時間"][:19])} · 上傳 {e(r["上傳時間"][:19])}</div></div></div>')
        cards.append(f'<section class="card" data-q="{e(" ".join(r["路徑"] for r in g).lower())}"><header><b>#{i}</b> '
                     + "".join(f'<span class="b">{e(b)}</span>' for b in badges) + "</header>" + "".join(trs) + "</section>")
    page = f"""<!doctype html><html lang="zh-Hant"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>重複檔案比較</title><style>
:root{{--bg:#f6f7f9;--fg:#1c2126;--mut:#5d6773;--card:#fff;--line:#dfe3e8;--acc:#2563eb}}
@media(prefers-color-scheme:dark){{:root{{--bg:#14171a;--fg:#e8ebee;--mut:#9aa5b1;--card:#1d2226;--line:#2c333a;--acc:#6ea0ff}}}}
body{{margin:0;font:15px/1.5 system-ui,"Noto Sans TC",sans-serif;background:var(--bg);color:var(--fg)}}
main{{max-width:980px;margin:0 auto;padding:20px 14px 60px}}h1{{font-size:22px;margin:0 0 4px}}
.sum{{color:var(--mut);margin-bottom:14px}}input{{width:100%;box-sizing:border-box;padding:10px 12px;border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--fg);font:inherit;margin-bottom:14px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:10px;margin-bottom:12px;overflow:hidden}}
header{{padding:10px 14px;border-bottom:1px solid var(--line);display:flex;gap:8px;flex-wrap:wrap;align-items:center}}
.b{{font-size:12px;padding:2px 8px;border-radius:99px;background:color-mix(in srgb,var(--acc) 14%,transparent);color:var(--acc)}}
.row{{display:flex;gap:12px;padding:10px 14px;border-top:1px solid var(--line)}}.row:first-of-type{{border-top:0}}
.row img,.nothumb{{width:88px;height:88px;object-fit:cover;border-radius:6px;flex:none;background:var(--line)}}
.nothumb{{display:flex;align-items:center;justify-content:center;font-size:12px;color:var(--mut)}}
.info{{min-width:0}}.name{{font-weight:600;word-break:break-all}}.dir{{color:var(--mut);font-size:13px;word-break:break-all}}.meta{{color:var(--mut);font-size:12.5px;margin-top:2px}}
</style></head><body><main><h1>重複檔案比較</h1>
<div class="sum">內容完全相同(雜湊值一致)共 {len(groups)} 組,多餘副本約佔 {human(waste)}。只供比較,這份報告沒有改動任何檔案。</div>
<input id="q" placeholder="搜尋檔名或資料夾…" oninput="f(this.value)">
{''.join(cards)}
<script>function f(v){{v=v.toLowerCase();document.querySelectorAll('.card').forEach(c=>c.style.display=c.dataset.q.includes(v)?'':'none')}}</script>
</main></body></html>"""
    Path(a.out).write_text(page, encoding="utf-8")
    print(f"{len(groups)} 組重複,縮圖 {sum(1 for t in thumbs.values() if t)}/{len(thumbs)}。輸出:{a.out}")


if __name__ == "__main__":
    main()
