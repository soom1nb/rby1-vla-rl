# Pass 1 블라인드 검토 — 영역 G: 실시간성·동시성

- 이번 호출은 GEMINI_CROSSVAL §1의 Pass 1이다. 통합 근거(`docs/merge/`)와 Claude 자체 검토는 첨부하지 않았다. 코드, 위 §2 사양(보충 포함), 참조 발췌만으로 판단한다.
- 범위는 영역 G다. 다른 영역의 결함을 발견하면 적되 영역 칸에 그 영역을 쓴다.
- 첨부: `docs/crossval/CODEMAP.md`(코드 지도), 코드 사본(줄 번호 포함), 참조 발췌(`_prompts/ref/`). 첨부되지 않은 파일은 "확인하지 못한 것"에 적는다.

## 체크리스트 (GEMINI_CROSSVAL §4)

### G. 실시간성·동시성
- 30 Hz 루프에서 블로킹 I/O(디스크 저장, 네트워크, 로그)가 제어 주기를 막지 않는가.
- 관측 지연·추론 timeout 처리. chunk 요청 중 정지 시간이 hold 1 s보다 짧게 보장되는가.
- 체크포인트 교체가 원자적인가(임시 파일 → rename). 1 에피소드 지연 시 actor가 반쯤 쓰인 파일을 읽을 수 있는가.

## 볼 곳

30 Hz 루프(`executor/episode_runner.py`, `executor/rby1_env.py`)의 블로킹 I/O, 추론 timeout과 hold 1 s의 관계(`executor/pi05_client.py`), 영상 기록(`tools/episode_logger.py`), 스냅숏 교환의 원자성(`executor/exchange.py`, `rl/learner_service.py`), watchdog 프로세스.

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

공통 규칙 §6 형식으로 쓴다. 지적 ID는 `G-01`부터 매긴다. 3절(Pass 2 결과)은 "해당 없음"으로 둔다. 근거 없는 일반론, 칭찬, 기능 요약은 쓰지 않는다. 결함이 없으면 그 항목을 커버리지 표에 "확인함, 문제 없음"으로 적는다.
