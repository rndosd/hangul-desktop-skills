---
name: hwpx-windows-finalize
description: "Verify edited or created HWPX files in installed Hancom Hangul on Windows, including opening, print layout, and save/reopen checks when needed. Called from the hwpx skill; not a starting point for writing or editing."
---

# Windows 한글 실제 검증

`hwpx`에서 필요할 때만 온다. PDF와 쪽 확인은 `hwpx`의 `pdf` 명령으로 끝난다. 여기는 저장·재열기 확인과 실패 처리를 맡는다.

| 상황 | 할 일 |
|---|---|
| 한글에서 저장하고 다시 열어 확인 | `scripts/run_native_job.py 원본 --mode SaveAs --output 새.hwpx --pdf 새.pdf --run 새폴더 --context ordinary-shell` |
| 100쪽 안팎의 긴 PDF | `pdf … --timeout 900` |
| `batch` 결과의 최종 판정(`swap`·`cell` 결과에는 읽지 않는다) | [판정 기준](references/acceptance-policy.md) |
| 실행 실패, 보안 모듈 | [장애 처리](references/hancom-com-failures.md) |
| 파일 보존 비교 | [보존 검사](references/native-file-roundtrip-audit.md) |
| 표 높이·그림·쪽 흐름 | [표 높이](references/native-measured-table-height.md), [개체](references/object-placement-validation.md), [배치](references/layout-validation.md) |
| 한글 직접 편집, 그 밖의 도구 | [상세 도구](references/detailed-workflows.md), [native 작성](references/native-writing.md) |

- 원본과 후보를 덮어쓰지 않는다. 같은 파일의 유효한 결과는 다시 쓴다.
- 샌드박스에서 차단되면 승인받은 명령 하나만 평소 계정으로 실행한다. 승인이 안 되면 미확인으로 멈춘다.
- 시간 초과·결과 불명이면 반복하지 말고 영수증, 출력, [남은 프로세스](references/owned-exit-check.md)를 확인한다. 사용자의 한글은 닫지 않는다.
- 레지스트리·권한·실행 정책·DLL을 바꾸지 않는다. 필요하면 이유를 알리고 멈춘다.
- 열기 성공(PASS_NATIVE)은 내용과 모든 쪽을 눈으로 확인한 것과 다르다.
