# Pass 1 블라인드 검토 — 영역 F1: 안전 1: 명령 경로·정지·hold·DB

- 이번 호출은 GEMINI_CROSSVAL §1의 Pass 1이다. 통합 근거(`docs/merge/`)와 Claude 자체 검토는 첨부하지 않았다. 코드, 위 §2 사양(보충 포함), 참조 발췌만으로 판단한다.
- 범위는 영역 F1다. 다른 영역의 결함을 발견하면 적되 영역 칸에 그 영역을 쓴다.
- 첨부: `docs/crossval/CODEMAP.md`(코드 지도), 코드 사본(줄 번호 포함), 참조 발췌(`_prompts/ref/`). 첨부되지 않은 파일은 "확인하지 못한 것"에 적는다.

## 체크리스트 (GEMINI_CROSSVAL §4)

### F. 안전
- **로봇으로 가는 모든 명령이 안전 모듈을 통과하는가.** 우회 경로를 grep으로 확인하라(SDK 명령 빌더를 직접 부르는 곳).
- `safety.yaml` 누락·placeholder 시 거부. 토크·전류 임계, 작업공간 박스, over_insertion, 속도 한계.
- 정지 경로에서 `disconnect()`(그리퍼 전원 차단 → 커넥터 낙하 위험)를 부르지 않는가.
- hold 1 s가 실제 명령에 적용되는가(상수만 바꾸고 전달되지 않는 경우).
- 예외 발생 시 로봇이 마지막 목표를 계속 추종하는 경로가 없는가. watchdog 동작.
- 단계 강제(dry → base_only → 보정 0 → train)를 인자나 파일 조작으로 쉽게 우회할 수 있는가.
- 로봇 DB 설정(저역통과 필터 등)을 바꾸는 코드가 없는가.

## 볼 곳

모든 송신이 `safety/checks.py`를 지나는지(`executor/rby1_env.py`, `executor/episode_runner.py`), 정지 경로(`robot/hold_rby1.py` cancel, `safety/watchdog.py`), hold 1 s가 실제 명령까지 전달되는지(`ref/lerobot_rby1_command_builders.txt`의 기본 600 s), 로봇 DB 쓰기(`ref/lerobot_rby1_plugin.txt`의 `configure`가 `set_parameter`를 부르는데 우리 서브클래스가 막는지), `disconnect` 미사용, 예외 시 마지막 목표 추종.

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

공통 규칙 §6 형식으로 쓴다. 지적 ID는 `F1-01`부터 매긴다. 3절(Pass 2 결과)은 "해당 없음"으로 둔다. 근거 없는 일반론, 칭찬, 기능 요약은 쓰지 않는다. 결함이 없으면 그 항목을 커버리지 표에 "확인함, 문제 없음"으로 적는다.
