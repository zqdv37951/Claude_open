#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""只做登入:顯示裝置代碼、等你在網頁輸入,成功後把可續期的 token 存進快取。
需要環境變數 GRAPH_CLIENT_ID(說明見 onedrive_times.py)。之後 onedrive_times.py、
onedrive_fix_times.py、onedrive_container_time.py 都會直接用快取,過期自動續期。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import onedrive_times as ot  # noqa: E402

if __name__ == "__main__":
    ot.get_token()
    print(f"登入完成,token 已存到 {ot._cache_path()}(只有你的帳號能讀)", flush=True)
