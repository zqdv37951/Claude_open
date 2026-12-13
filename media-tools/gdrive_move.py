#!/usr/bin/env python3
"""依清單搬移 Google Drive 項目(只改「父資料夾」,不刪、不改名、不改內容)。預設預覽,--apply 才真的搬。
清單 CSV 欄位:id、來源路徑、目的id、目的路徑。搬之前把每個項目原本的父資料夾存進 --backup CSV,搬完逐筆讀回核對。
授權同 gdrive_scan.py(環境變數 GOOGLE_API + --token-file)。
"""
import argparse, csv, json, urllib.parse, urllib.request
import gdrive_scan as g


def call(method, url, tok, body=None):
    for i in range(5):
        try:
            data = json.dumps(body).encode() if body is not None else None
            req = urllib.request.Request(url, data=data, method=method,
                                         headers={"Authorization": "Bearer " + g.access_token(tok), "Content-Type": "application/json"})
            return json.load(urllib.request.urlopen(req, timeout=60))
        except Exception as e:
            if i == 4: raise
            import time; time.sleep(2 ** i)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("plan"); ap.add_argument("--token-file", required=True)
    ap.add_argument("--backup", required=True); ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    plan = list(csv.DictReader(open(a.plan, encoding="utf-8-sig")))
    rows, bad = [], 0
    for r in plan:
        f = call("GET", f"{g.API}/files/{r['id']}?fields=id,name,parents,trashed,ownedByMe,capabilities(canMoveItemWithinDrive)", a.token_file)
        ok = not f.get("trashed") and f.get("capabilities", {}).get("canMoveItemWithinDrive", True)
        d = call("GET", f"{g.API}/files?q={urllib.parse.quote(chr(39)+r['目的id']+chr(39)+' in parents and trashed=false and name='+chr(39)+f['name'].replace(chr(39), chr(92)+chr(39))+chr(39))}&fields=files(id)", a.token_file)["files"]
        clash = bool(d)
        print(("可搬" if ok and not clash else "跳過"), "|", r["來源路徑"], "→", r["目的路徑"], "| 目的地同名:", "有" if clash else "無")
        if not ok or clash: bad += 1; continue
        rows.append((r, f["parents"]))
    print(f"可搬 {len(rows)} 筆,跳過 {bad} 筆")
    if not a.apply: return
    w = csv.writer(open(a.backup, "w", newline="", encoding="utf-8-sig")); w.writerow(["id", "來源路徑", "原父資料夾id", "目的id", "目的路徑"])
    for r, ps in rows: w.writerow([r["id"], r["來源路徑"], ";".join(ps), r["目的id"], r["目的路徑"]])
    fails = 0
    for r, ps in rows:
        q = urllib.parse.urlencode({"addParents": r["目的id"], "removeParents": ",".join(ps), "fields": "id,parents"})
        call("PATCH", f"{g.API}/files/{r['id']}?{q}", a.token_file, {})
        now = call("GET", f"{g.API}/files/{r['id']}?fields=parents,trashed", a.token_file)
        good = now["parents"] == [r["目的id"]] and not now.get("trashed")
        fails += not good
        print("核對", "OK" if good else "不符", "|", r["來源路徑"])
    print("完成,不符", fails)


if __name__ == "__main__":
    main()
