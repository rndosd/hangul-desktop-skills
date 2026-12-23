# 실행 경로

[SKILL.md](../SKILL.md)의 ‘하나만 고르기’가 기준이다. 글·표·그림·줄은 `swap`, 글꼴·정렬은 [`layout`](simple-entry.md#글꼴정렬행-높이), 그 밖은 [전문 기능 색인](tool-catalog.md)에서 한 줄을 고른다.

## 실행 경로 선택

공통 명령과 MCP는 `vendor/hwpx`·`vendor/hwpx_automation`의 같은 코드를 쓴다. MCP는 `scripts/hwpx_mcp.py`가 그 코드를 먼저 고른다. 설치를 바꾼 뒤 이미 떠 있던 MCP는 다시 연결해야 한다. 한 경로가 해시 불일치·보존 실패·소유권 오류로 멈추면 다른 경로로 우회하지 않는다.
