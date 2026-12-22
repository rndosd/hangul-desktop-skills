# 전문 기능 색인

글·표·그림·줄을 고치는 일은 `swap` 하나로 한다([상세](source-template-reuse.md)). 여기서는 필요한 줄의 문서 **하나만** 연다. `mcp__hwpx__…` 도구는 연결되어 있을 때만 쓰고, 정확한 인자는 [도구 계약](tool-contract.generated.md)에서 그 이름만 찾는다.

## 읽기·확인

| 할 일 | 도구 | 문서 |
|---|---|---|
| 글자 서식·각주까지 읽기, 마크다운·JSON 변환 | `hwpx_extract_json`, `hwpx_to_markdown` | [읽기](workflows-reading.md) |
| 두 문서 비교, 신구대조표, 붙임·표 번호 검사 | `doc_diff`, `inspect_reference_consistency` | [비교·대량](workflows-bulk-compare.md) |
| 개인정보 찾기·가리기 | `scan_personal_info` | [개인정보](workflows-pii.md) |
| 공문서 표기 규정 검사 | `inspect_official_document_style` | [규정](official-document-rules.md) |
| 한글 없이 화면으로 훑어보기 | `render_preview` | [미리보기](workflows-preview.md) |
| 열리지 않는 파일 복구 | `repair_hwpx` | [API](api.md) |
| `.hwp`를 `.hwpx`로 | `HwpxConverter.exe` | [변환](workflows-hwp-conversion-windows.md) |

## 만들기·채우기

| 할 일 | 도구 | 문서 |
|---|---|---|
| 여러 명분 상장·안내장(명단 CSV/XLSX) | `mail_merge` | [비교·대량](workflows-bulk-compare.md) |
| 사진대지·명패·조직도, 표 합계·평균 | `build_image_grid`, `build_meeting_nameplates`, `build_organization_chart`, `table_compute` | [비교·대량](workflows-bulk-compare.md) |
| 누름틀·라벨 칸이 섞인 낯선 양식 | `analyze_form_fill` → `apply_form_fill` → `verify_form_fill` | [양식](workflows-forms.md) |
| 평가계획 | `apply_evalplan_fill` | [평가계획](workflows-evalplan.md) |
| 시험지 조판 | `compose_exam`, `verify_question_splits` | [시험지](workflows-exam.md) |
| 기안문·운영계획서 새로 쓰기, 수식, 차트 | `compose_official_draft`, `create_document_from_plan`, `add_equation`, `add_chart` | [저작](workflows-authoring.md) |
| 다른 문서의 블록을 서식째 옮기기 | 한글 블록 저장, `dump_document_blueprint` | [블록 저장](native-block-reuse.md), [이식](workflows-agent-blueprint.md) |

## 넣기·꾸미기

| 할 일 | 도구 | 문서 |
|---|---|---|
| 직인·관인 | `place_seal`, `check_seal_compliance` | [양식](workflows-forms.md) |
| 자동 차례·상호 참조 | `add_toc`, `add_cross_reference`, `verify_toc` | [차례](workflows-toc.md) |
| 변경 추적, 메모 | `add_tracked_edit`, `add_memo_by_anchor` | [변경 추적](workflows-redline.md) |
| 용지·여백, 머리말·쪽 번호 새로 넣기, 목록 서식, 글자 서식, 칸 병합·나누기 | `set_page_setup`, `set_header_footer`, `set_page_number`, `set_list_format`, `format_text`, `merge_table_cells` | [편집](workflows-editing.md) |
| 기존 쪽 번호 위치·첫 쪽 숨김 | `native_page_settings_cli.py` | [쪽 설정](existing-native-page-settings.md) |
| 칸 정렬·안 여백 / 테두리·배경 | `safe_cell_layout.py`, `safe_cell_spacing.py` / `safe_cell_decoration.py` | [정렬](cell-merge-alignment.md), [여백](cell-spacing-wrap.md) / [선](cell-borders-diagonals.md) |
| 긴 표의 제목 행 반복·쪽 나눔 | `safe_table_flow.py` (2~3단 제목: `safe_table_header.py`) | [표 흐름](existing-table-flow.md), [병합 제목](merged-table-headers.md) |
| 소계·합계 강조, 천 단위 쉼표 | `safe_summary_style.py` | [합계](summary-rows.md) |
| 링크 주소 / 책갈피 이름 바꾸기 | `hyperlink_target_cli.py` / `bookmark_rename_cli.py` | [링크](existing-hyperlink-target.md) / [책갈피](existing-bookmark-rename.md) |
| 사진과 긴 설명 배치 | | [사진·캡션](picture-caption-layout.md) |
| 어절이 어색하게 꺾임 / 몇 줄이 다음 쪽으로 넘침 | `safe_table_columns.py` / `native_vertical_fit_cli.py` | [어절](word-flow.md) / [여백 맞춤](existing-vertical-margin-fit.md) |
| 길어져 잘리는 표를 여러 쪽으로 나누기 | `expanded_table_flow_cli.py` | [표 나누기](existing-expanded-table-flow.md) |
| 설명 문단 내어쓰기 | `hanging_explanation_cli.py` | [내어쓰기](existing-hanging-explanations.md) |
| 큰 제목·표 앞뒤 간격 | `native_report_spacing_cli.py` | [간격 조정](native-report-spacing.md) |
| 소계·합계 행을 같은 쪽에 묶기 | `summary_row_group_cli.py` | [합계 행 묶기](summary-row-group.md) |
| 오른쪽 쪽 번호와 꼬리말 간격 | `native_footer_clearance_cli.py` | [꼬리말 간격](existing-native-footer-clearance.md) |

## 연동과 개발

| 할 일 | 문서 |
|---|---|
| `batch` 요청 형식, 낯선 구조의 묶음 편집 | [문서 명령](workflows-agent-document.md) |
| 상태를 이어 가는 자동 작업, 비동기 한글 출력 | [자동 작업](workflows-autonomous.md), [한글 출력](workflows-real-hancom-render.md) |
| 제출 증거 형식 | [증거 계약](evidence-contract.md) |
| 파이썬 API, 5.0 이전 코드 옮기기 | [API](api.md), [core](migration-core-5.0.md), [MCP](migration-mcp-5.0.md) |
