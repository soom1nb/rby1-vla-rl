# Pass 1 블라인드 검토 — 영역 A: 행동 공간 일관성

- 이번 호출은 GEMINI_CROSSVAL §1의 Pass 1이다. 통합 근거(`docs/merge/`)와 Claude 자체 검토는 첨부하지 않았다. 코드, 위 §2 사양(보충 포함), 참조 발췌만으로 판단한다.
- 범위는 영역 A다. 다른 영역의 결함을 발견하면 적되 영역 칸에 그 영역을 쓴다.
- 첨부: `docs/crossval/CODEMAP.md`(코드 지도), 코드 사본(줄 번호 포함), 참조 발췌(`_prompts/ref/`). 첨부되지 않은 파일은 "확인하지 못한 것"에 적는다.

## 체크리스트 (GEMINI_CROSSVAL §4)

### A. 행동 공간 일관성 — 녹화 → 변환 → openpi 변환 → 서버 → 동기 실행기 → 로봇
- 16D 순서가 모든 단계에서 같은가. 그리퍼 인덱스가 뒤바뀌는 곳은 없는가.
- delta 관절의 기준 상태가 **chunk 요청 시점의 상태**로 일관되게 쓰이는가. chunk 경계(20스텝마다)에서 목표가 튀는지.
- 단위(rad, m)와 정규화/역정규화 위치가 맞는가. 녹화된 action이 실제 전송된 목표인가.

## 볼 곳

녹화(`data/stage_recorder.py`, `robot/recording_rby1.py`) → openpi 변환(`ref/openpi_rby1_config.txt`, `ref/openpi_rby1_policy.txt`) → ZMQ 서버(`ref/openpi_zmq_policy_server.txt`, `tools/mock_pi05_server.py`) → 클라이언트(`executor/pi05_client.py`) → 시도 루프(`executor/episode_runner.py`) → 송신(`robot/hold_rby1.py`). 사전계산(`data/precompute_base_actions.py`)이 같은 변환을 쓰는지도 본다.

## 재현 테스트 아이디어 (GEMINI_CROSSVAL §5, 이 영역에 맞는 것만)

- residual 출력 0 → `q_cmd == a_base` (정확히 같음, 왼팔 외 차원 포함)
- 회전 플래그 off → 회전 성분 정확히 0
- 한계 위반 주입 → F8로 저장, 보상 0, 버퍼에 포함
- 시스템 결함 주입 → 무효, 버퍼에 미포함
- timeout 에피소드의 n-step target 값이 의도대로인지
- 체크포인트 저장 → 재개 → 같은 배치에서 같은 loss
- `safety.yaml` placeholder → 실행 거부
- 동기 실행기의 a_base와 사전계산 a_base가 같은 관측 열에서 일치

---

## 출력

공통 규칙 §6 형식으로 쓴다. 지적 ID는 `A-01`부터 매긴다. 3절(Pass 2 결과)은 "해당 없음"으로 둔다. 근거 없는 일반론, 칭찬, 기능 요약은 쓰지 않는다. 결함이 없으면 그 항목을 커버리지 표에 "확인함, 문제 없음"으로 적는다.
