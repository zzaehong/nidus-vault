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
- 사이드바 탭 4개: 폴더(트리, 파일 종류별 아이콘) / 최근(수정 시각 내림차순, 상대 시각) / 검색(파일명+텍스트 내용, 스니펫; 1MB 초과·바이너리·vault 밖 링크 제외) / 소통(전체 메모 모아보기, 클릭하면 해당 문서로 이동, 새 메모·답글 작성).
- html은 iframe(sandbox, 스크립트만 허용), 마크다운은 렌더가 기본(표·중첩 목록·인용·링크·인라인 코드·체크박스·frontmatter 접기, 원문 보기 토글; 모든 텍스트는 이스케이프, 링크는 http(s)/mailto/상대경로만, 이미지 문법 `![]()`은 미지원), 텍스트는 원문, 이미지는 그림, 그 외는 파일 정보.
- 선택한 탭·열린 파일·폴더 펼침은 vault별로 브라우저 localStorage에 기억.
- 메모는 vault 안 `.nidus-feedback.jsonl`에 한 줄씩 추가(append-only, 원본 문서는 수정 안 함). 옛 줄의 status 필드는 무시.

### 피드백 파일 형식 (AI가 읽고 답하기)
한 줄 = JSON 하나(UTF-8):

    {"id":"3fa9c1d20b7e","ts":"2026-12-06T10:00:00+0900","path":"sub/doc.html","note":"3절 근거 부족","reply_to":"<답하는 대상 id, 선택>"}

- `id`: 항목 고유값(앱이 생성). AI가 답글을 쓸 땐 임의의 고유 문자열을 새로 정해 파일 끝에 한 줄 append(`path`는 같은 문서, `reply_to`에 대상 id). 앱 API는 존재하지 않는 `reply_to`를 거부하지만, 파일에 직접 쓴 줄은 그대로 읽는다.
- `path`는 vault 기준 상대 경로. 깨진 줄은 건너뜀. 기존 줄은 고치거나 지우지 않는다.
- vault 밖 경로(.., 절대경로, 심볼릭 링크)와 다른 Host/Origin 요청은 차단.
- 위 정적 사이트 생성(vault.py)은 그대로 유지.
