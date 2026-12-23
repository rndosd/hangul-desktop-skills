# 개요로 조립

기본 조립은 고른 양식의 부품을 개요 순서로 붙이는 `assemble`로 한다. 어떤 요소를 어디에 쓸지(틀 세우기)는 [조립 개요 설계](outline-design.md)를 따른다.

```powershell
& $taskLauncher assemble --template plan-school --describe
& $taskLauncher assemble --template plan-official --check --outline 개요.json
& $taskLauncher assemble --template plan-official --outline 개요.json --output 계획.hwpx --pdf 계획.pdf --run 작업폴더/assemble-run --context host-approved
```

`--describe`는 한글을 열지 않고 그 양식의 `roles`(그대로 그리는 역할), `substitutes`(대신 그리는 역할), `tables`(표 역할·칸 수·칸 순서 `columns`), `cover`(표지 항목·필수·붙여 넣는 곳, 좁은 칸의 글자 수 `limits`)를 알려 준다. 개요는 이것만 보고 쓴다. `--check`는 조립과 같은 개요 검사를 한글 없이 1초 안에 하고 `CHECKED`(대신 그릴 곳 `substitutions` 포함)나 거부 사유를 낸다. 한글은 켤 때마다 화면 초점을 잠깐 가져가므로, 조립 전에 `--check`로 고쳐 실행 횟수를 줄인다.

```json
{"schema":"hwpx.assembly-outline.v1","template":"plan-official",
 "cover":{"title":"학업성취도 평가 시행계획","date":"2027. 3. 15.","organization":"○○도교육청"},
 "nodes":[{"t":"chapter","text":"평가 개요"},
          {"t":"heading","level":1,"text":"평가의 목적"},
          {"t":"item","text":"성취 수준을 진단함."},{"t":"dash","text":"세부 내용"},{"t":"note","text":"참고 사항"},
          {"t":"table","role":"schedule","rows":[["3. 15.(월)","시행계획 안내",""]]}]}
```

## 개요 규칙

- 번호(Ⅰ, 1., 가., 1), ①)는 조립이 매긴다. 문구에 번호나 기호를 넣지 않는다. 절을 빼면 뒤 번호가 당겨진다.
- `heading` level 2는 1 아래, 3은 2 아래에만 둔다. "목적: …"처럼 이름표가 붙는 줄은 `item` 문구에 그대로 쓴다.
- 문구는 줄바꿈·탭 없이 한 문단씩 넣는다. 빈 문구와 `[항목]` 같은 자리표시 문구는 거부한다.
- 어느 노드든 `"pageBreakBefore": true`면 새 쪽에서 시작한다. 그 밖의 쪽 나눔은 한글이 정한다(분량을 늘리려고 쓰지 않는다).
- 표지 항목은 `title`·`subtitle`·`date`·`organization`·`department`. 양식에 자리가 없는 항목은 `--describe`의 `cover.carried`에 적힌 자리에 붙는다(`substitutions`에 남는다). `cover.inBody`에 나온 항목은 붙일 자리도 없어 표지에 주면 거부하므로 본문 `item`으로 쓴다. 필수는 `cover.required`.

## 공통 어휘

모든 조립 양식(등록한 양식 포함)은 같은 어휘를 쓴다. 양식에 없는 역할은 가까운 부품이 대신 그리고 결과 `substitutions`에 남는다. 대신 그린 곳은 사용자에게 알린다.

| `t` | 뜻 | 없을 때 |
|---|---|---|
| `chapter` | 장(Ⅰ 상자·Ⅰ 띠·번호 탭) | `subhead` → `heading` 1 → `task` |
| `heading` level 1·2·3 | 1. / 가. / 1) 제목 | 2→1, 3→2, 1→`task`→`subhead` |
| `task` | 네모 번호 과제 ①② | `heading` 1 → `subhead` |
| `subhead` | □ 번호 없는 소제목 | `task` → `heading` 1 |
| `lead` | ❍ 머리 문단 | `item` |
| `item` / `dash` / `dot` | ○ / - / ‧ 항목 | `dot`→`dash`→`item` |
| `note` / `arrow` | ※ 참고 / ⇒ 결과 | `dash` |
| `point` | ① 원 번호 줄 | `item` |
| `box` | ◈ 강조 상자 | `lead` → `item` |

## 표

- `"role"`로 고른다: `schedule`(일정·프로그램), `grid`(구분·내용), `steps`(가로 단계 흐름), `targets`(대상별 현황), `indicators`(과제별 성과지표). 같은 역할이 없으면 칸 수가 같은 반복 표가 대신하고, 없으면 표 목록을 알려 주며 거부한다. 한 양식에 같은 역할 표가 여럿이면 `"part"`로 고른다.
- `rows`의 한 항목이 반복 묶음 하나(1~100개)이며, 칸은 `--describe`의 `columns` 순서로 `cells`개를 적는다. 칸 하나에 여러 문단은 `["가", "나"]`, 빈 칸은 `""`. 첫 칸이 기간인 표에 날짜를 둘째 칸에 넣으면 거부한다.
- 제목 행은 선택 `"header"`로 바꾼다. `--describe`에 `headerRequired`가 있는 표는 제목 행이 원본 문서의 낱말이라 `"header"`를 반드시 적는다(안 적으면 거부). 합계 줄이 있는 표(`footerCells`)는 `"footer"`에 값 칸만, 줄 이름이 정해진 고정 표(`rowLabels`)는 `"values":{"줄 이름":[값 칸]}`로 적는다.

## 양식별 차이

| 양식 | 표지 | 장 | 표 | 따로 알 것 |
|---|---|---|---|---|
| `plan-official` 공문서형 | 그라데이션 띠 표지 쪽 | 검은 네모 Ⅰ, 상자 번호 1. | `schedule`(기간·○업무·비고), `grid` | |
| `plan-school` 학교형 | 표지 없음, 첫 쪽 제목 띠 | 번호 탭 1·2·3 | `steps`(4단계, 묶음 하나) | 장 앞에 □·❍로 근거·목적을 쓸 수 있다. 쪽 번호 없음 |
| `plan-education` 교육사업형 | 표지 쪽 | 번호 탭 | `targets`(6칸) | 장 앞에 □·❍ 가능 |
| `plan-project` 사업형 | 표지 쪽 | Ⅰ 띠, 번호 탭 1. | `grid`(3칸, `header` 필수), `indicators` | 선택 `"summary":{"title":…,"nodes":[…]}`가 표지 다음 요약 쪽이 된다 |
| `report-brief` 결과요약형 | 제목 띠(라벨 `subtitle` 4자 이내: 결과·보고 + `title`) | 없음(□가 맨 위) | `table1`(5칸 결과표, `header` 필수), `table2`(구분·핵심 내용) | 1~2쪽, 쪽 번호 없음. 날짜·기관은 본문에 |
| `event-plan` 행사계획형 | 제목 띠(라벨 4자 이내: 안내·계획 + 제목) | 없음(□가 맨 위) | `schedule`(시간·내용·비고) | 일시·장소·참석자·날짜·기관은 "(일시/장소) …" `item`. 부품이 □와 ○뿐이라 `dash`·`dot`·`note`도 ○로 그려진다. 세부는 한 ○ 문장에 담거나 표에 넣는다 |

## 결과 확인

한글을 한 번 열어 부품을 붙이고 저장·재열기·PDF를 만든다. 결과의 `assembly`는 자리표시가 남지 않았는지와 요청한 문구·표 행 수를 확인한 값이고, `wrapAlignment`·`pageLayout`은 PDF 배치 경고다. 제목만 쪽 끝에 남으면 조립이 그 제목을 다음 쪽으로 넘겨 한 번 더 만든다(`titlesMovedToNextPage`). 표가 쪽 경계에서 1행만 남고 나뉘면 그 표와 바로 위 제목을 다음 쪽으로 옮겨 본 뒤, 쪽 아래가 크게 비지 않을 때만 그 결과를 쓴다(`tablesMovedToNextPage`). `PASS_NATIVE` 뒤에도 쪽 이미지를 본다([preview](simple-entry.md#쪽-그림)).

이미 등록한 양식은 `assemble --catalog 양식폴더 --template 양식ID`로 고른다. 원문을 그대로 쓸 부분은 블록(`{"t":"block","part":"이름"}`)으로 넣는다. 결과의 `blocks`에서 원문을 확인한다.

## 목차·열 너비·재현 개요

- ‘목차’·‘차례’ 면이 있으면 PDF의 인쇄 번호와 대조해 확실한 숫자만 고친다. `tocCorrection.changed`가 고친 숫자이고, 정하지 못한 항목이 남으면 `REVIEW_TOC`다.
- 긴 항목명이 한 글자씩 꺾이면 병합 없는 가변 표에 `"columnWeights": [2, 1, 1]`을 준다(전체 폭 유지, `sourceGrid`와 함께 쓰지 않음).
- 표의 `caption`은 그 표에 캡션 자리가 있을 때만 들어간다.
- 기존 개요의 `formatted` 문단은 `part`와 `runs`의 개수·순서를 지키고 글만 바꾼다. `block`은 원문까지 가져오므로 새 내용에는 필요한 것만 쓴다.
