#!/usr/bin/env python3
"""唯讀掃描 Google Drive:列出所有未刪除的檔案(含路徑、大小、md5、類型、修改時間),輸出 CSV。
不會修改、移動或刪除任何東西。授權用環境變數 GOOGLE_API(OAuth 用戶端 JSON)與 --token-file(含 refresh_token)。
用法:python gdrive_scan.py --token-file gd_token.json --out gd_files.csv
"""
import argparse, csv, json, os, time, urllib.parse, urllib.request

API = "https://www.googleapis.com/drive/v3"
FIELDS = "nextPageToken,files(id,name,mimeType,parents,size,md5Checksum,sha1Checksum,modifiedTime,createdTime,shared,ownedByMe,trashed,quotaBytesUsed)"


def client():
    j = json.loads(os.environ["GOOGLE_API"])
    return j.get("installed") or j.get("web") or j


def access_token(path):
    t = json.load(open(path))
    if time.time() < t.get("obtained", 0) + t.get("expires_in", 3600) - 120:
        return t["access_token"]
    c = client()
    d = urllib.parse.urlencode({"client_id": c["client_id"], "client_secret": c["client_secret"],
                                "refresh_token": t["refresh_token"], "grant_type": "refresh_token"}).encode()
    r = json.load(urllib.request.urlopen(urllib.request.Request(c["token_uri"], data=d)))
    t.update(r); t["obtained"] = time.time()
    open(path, "w").write(json.dumps(t)); os.chmod(path, 0o600)
    return t["access_token"]


def get(url, tokfile, tries=6):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"Authorization": "Bearer " + access_token(tokfile)})
            return json.load(urllib.request.urlopen(req, timeout=60))
        except Exception as e:
            if i == tries - 1:
                raise
            time.sleep(2 ** i)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--token-file", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    files, page = [], None
    while True:
        q = {"q": "trashed=false", "pageSize": 1000, "fields": FIELDS, "spaces": "drive"}
        if page:
            q["pageToken"] = page
        j = get(API + "/files?" + urllib.parse.urlencode(q), a.token_file)
        files += j["files"]
        page = j.get("nextPageToken")
        print(len(files), end="\r", flush=True)
        if not page:
            break
    byid = {f["id"]: f for f in files}
    root = get(API + "/files/root?fields=id", a.token_file)["id"]

    def path(f, memo={}):
        if f["id"] in memo:
            return memo[f["id"]]
        p = f.get("parents", [None])[0]
        base = "" if p in (None, root) else (path(byid[p]) + "/" if p in byid else "(他人的資料夾)/")
        memo[f["id"]] = base + f["name"]
        return memo[f["id"]]

    with open(a.out, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "路徑", "類型", "大小", "md5", "sha1", "修改時間", "建立時間", "共用", "自己擁有"])
        for f in files:
            w.writerow([f["id"], path(f), f["mimeType"], f.get("size", ""), f.get("md5Checksum", ""), f.get("sha1Checksum", ""),
                        f.get("modifiedTime", ""), f.get("createdTime", ""), f.get("shared", ""), f.get("ownedByMe", "")])
    print("\n共", len(files), "筆 →", a.out)


if __name__ == "__main__":
    main()
