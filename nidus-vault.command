#!/bin/sh
# 앱 시작: 로컬 서버(127.0.0.1) + 브라우저. 종료는 이 창에서 Ctrl+C.
cd "$(dirname "$0")" || exit 1
python3 -I app.py
