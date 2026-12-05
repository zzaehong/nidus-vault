더블클릭: nidus-vault.command
html 문서 폴더 -> 정적 사이트(인덱스·검색·태그 필터·백링크·깨진 링크). 표준 라이브러리만.

    python3 vault.py <문서폴더> <출력폴더>   # 예: python3 vault.py ./docs site
    python3 test_vault.py                    # 테스트

- 문서: `<meta name="title|summary|review|tags" content="...">`(tags는 쉼표 구분). meta 없으면 `<title>`.
- 출력: `index.html` + 문서 복사본(`</body>` 앞에 백링크 패널·인덱스 링크만 주입). 입력은 쓰지 않음.
- 상대 경로 .html 링크로 백링크 계산. 이미지 등 비html 파일은 복사하지 않음.
- file://로 열어도 동작, 외부 요청 없음.
