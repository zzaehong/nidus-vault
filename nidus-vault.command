#!/bin/sh
SRC=/Users/parkjaehong/Brick_by_Brick/nidus_office/outputs   # 입력 폴더
cd "$(dirname "$0")" || exit 1
python3 -I vault.py "$SRC" site && open site/index.html
