더블클릭: nidus-vault.command
html 문서 폴더 -> 정적 사이트(인덱스·검색·태그 필터·백링크·깨진 링크). 표준 라이브러리만.

    python3 vault.py <문서폴더> <출력폴더>   # 예: python3 vault.py ./docs site
    python3 test_vault.py                    # 테스트

- 문서: `<meta name="title|summary|review|tags" content="...">`(tags는 쉼표 구분). meta 없으면 `<title>`.
- 출력: `index.html` + 문서 복사본(`</body>` 앞에 백링크 패널·인덱스 링크만 주입). 입력은 쓰지 않음.
- 상대 경로 .html 링크로 백링크 계산. 이미지 등 비html 파일은 복사하지 않음.
- file://로 열어도 동작, 외부 요청 없음.

## 앱 (검토·피드백)
    python3 app.py [폴더] [--no-open]   # 또는 nidus-vault.command 더블클릭. 종료는 Ctrl+C
    python3 test_app.py                  # 테스트

- 127.0.0.1:8765(사용 중이면 임의 포트)에서 브라우저 앱이 열림. 첫 화면에서 서버 폴더를 탐색하거나 경로를 입력해 vault 선택. 최근 폴더는 `~/.nidus-vault.json`에만 저장.
- 사이드바에 모든 파일 트리. html은 iframe(sandbox, 스크립트만 허용), md·텍스트·이미지는 읽기 렌더, 그 외는 파일 정보.
- 하단 바에서 문서별 피드백 메모 저장 -> vault 안 `.nidus-feedback.jsonl`에 한 줄씩 추가(append-only, 문서별 마지막 줄이 현재 값; 옛 줄의 status 필드는 무시). 원본은 수정하지 않음.
- 폴더 펼침 상태는 파일을 열어도 유지되고 vault별로 브라우저 localStorage에 기억. 열린 파일의 폴더는 자동 펼침.
- vault 밖 경로(.., 절대경로, 심볼릭 링크)와 다른 Host/Origin 요청은 차단.
- 위 정적 사이트 생성(vault.py)은 그대로 유지.
