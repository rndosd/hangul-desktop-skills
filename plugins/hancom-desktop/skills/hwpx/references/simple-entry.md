# 명령 모음

SKILL.md의 `cell`·`replace`·`swap`·`pdf`로 안 되는 일에만 읽는다. 앞부분 `& $py -X utf8 -B "$skill\scripts\hangul_task.py"`는 모든 명령이 같다. PowerShell 실행 정책이 허용하면 `scripts/Invoke-HangulTask.ps1`도 같은 일을 한다. 정책은 바꾸지 않는다.

| 명령 | 하는 일 |
|---|---|
| `compare 원본 결과` | 원본과 서식을 비교한다. 같으면 FORMAT_KEPT, 다르면 FORMAT_CHANGED와 차이를 보여 준다. |
| `cell` · `replace` · `swap` | 글·표·그림·줄 고치기. [상세](source-template-reuse.md#원본-내용만-바꾸기) |
| `pdf 새파일 새파일.pdf` | 한글로 열어 PDF와 쪽 그림. `pages`를 모두 보고 `warnings`를 확인 |
| `layout 원본 새파일 --request layout.json` | [글꼴·정렬·행 높이](#글꼴정렬행-높이) |
| `batch --request 요청.json` | [서식·구조 묶음 편집](#서식구조-묶음-편집) |
| `assemble` | [개요로 조립](assemble.md). 이미 등록한 양식은 `--catalog 양식폴더 --template 양식ID`로 지정 |
| `fill` | [준비된 양식 채우기](#준비된-양식-채우기) |
| `compose` | [파일 여러 개 이어 붙이기](#준비된-블록-조합) |
| `preview 파일.pdf --output 폴더` | [이미 있는 PDF의 쪽 그림](#쪽-그림) |
| `layout-check 파일 [--pdf 파일.pdf]` | 목록 내어쓰기·정렬·단계 서식 [경고](layout-rules.md). PDF 없이는 R1·R4를 재지 못한다 |
| `tool 이름.py 인자…` | 이 스킬 `scripts`의 다른 도구. 다른 폴더의 스크립트는 실행하지 않는다 |
| `doctor` | 환경 오류가 났을 때 Python·엔진 위치 확인 |

`inspect`·`text-plan`·`text`·`inspect-body`·`table`·`source`는 예전 요청 파일을 쓰는 프로그램을 위해 남아 있다. 새 작업은 `swap` 하나로 한다.

## 글꼴·정렬·행 높이

```json
{"schema":"hangul.layout.v1","expectedRevision":"sha256:현재 입력 해시",
 "groups":[{"role":"담당","table":1,"range":[2,3,6,3],"fontName":"휴먼명조","fontSizePt":11,"alignment":"CENTER","verticalAlignment":"CENTER","trimEmptyParagraphs":true}],
 "rowHeights":[{"table":1,"rows":[6],"heightMm":9}]}
```

- `range`는 `[첫 행, 첫 열, 끝 행, 끝 열]`이고 1부터 센다. 병합된 칸의 일부만 고를 수 없다.
- 글꼴은 그 문서에 이미 있는 이름을 쓴다. 안 적은 속성은 그대로다. 선·배경·병합은 바꾸지 않는다. 열 너비는 `swap`의 `widths`로 바꾼다.
- `trimEmptyParagraphs`는 내용이 있는 칸의 빈 문단만 지운다. 세로로 병합된 행의 높이는 바꿀 수 없다.

## 서식·구조 묶음 편집

문단 정렬·글자 서식·블록 이동처럼 `swap`에 없는 편집은 [요청 형식](workflows-agent-document.md#cli-재현)(`hwpx.agent-batch/v1`)으로 묶어 `batch`에 한 번 준다. 출력은 새 파일, `overwrite`는 false, `expectedRevision`은 현재 해시다. 글꼴·행 높이도 함께 바꾸면 `--layout layout.json`을 붙인다. 먼저 보여 줄 때만 `--dry-run`을 쓴다.

## 준비된 양식 채우기

기본 제공 3종(`plan-school`·`plan-education`·`plan-project`)은 [조립](assemble.md)이 먼저이고 `fill`은 조립이 실패했을 때 쓴다. 내가 등록한 칸 채우기 양식은 `--catalog`로 지정한다.

```powershell
fill --template plan-school                                      # 입력 항목 보기(기본 목록: assets/document-templates/full-plans.json)
fill --template plan-school --values 내용.json --output 결과.hwpx
```

- 조회한 항목 이름과 반복 목록만 채운다. `valueFrom`으로 이어진 자리는 입력하지 않는다.
- `sections`가 있는 구역은 `{"sections":{"activities":[영역1, 영역2]}}`처럼 내용 수만큼 늘리거나 뺀다. ①②③은 이어지고, 빈 목록은 구역을 지운다.
- 내용이 칸보다 많으면 버리지 않는다. 구역을 늘리거나 결과를 `swap`으로 고치고, 그래도 넣지 못한 내용은 알린다.

## 준비된 블록 조합

편집이 끝난 단일 구역 HWPX를 순서대로 붙인다. 한글이 직접 붙이고 저장·재열기·PDF까지 한다.

```powershell
compose --request composition.json --output 결과.hwpx --pdf 결과.pdf --run 작업폴더/새폴더 --context ordinary-shell
```

```json
{"schema":"hwpx.native-compose.v1","base":{"path":"첫 파일 절대경로.hwpx","sha256":"SHA256"},
 "blocks":[{"path":"다음 파일 절대경로.hwpx","sha256":"SHA256","join":"page"}]}
```

`blocks`는 1~20개, `join`은 `none`·`paragraph`·`page`·`section`이다. 용지·방향·여백이 다른 파일은 붙이지 않는다. 글꼴 통일이나 여백 맞춤은 하지 않으므로 먼저 고쳐 둔다. `--context`는 승인받아 실행할 때 `host-approved`다.

## 쪽 그림

`preview 결과.pdf --output 새폴더`가 쪽마다 그림을 만든다. `pages[].image.path`를 모두 열어 본다. 이미 `pdf`나 `compose`로 만든 그림이 있으면 다시 만들지 않는다.

## 결과 읽기

- 화면에는 상태와 문제만 나오고, 전체 기록은 결과 옆 `<파일명>.receipt.<해시>.json`에 있다(`batch`·`layout`·`fill`).
- `PASS_STRUCTURE`는 파일 구조까지만 확인한 것이고, 한글로 본 것은 `PASS_NATIVE`뿐이다.
- `BLOCKED`면 `reason`을 고쳐 한 번만 다시 한다. 결과 파일이나 영수증을 덮어쓰지 않는다.
