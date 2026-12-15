# Claude 자체 검토 (통합본 `integration/final`, Pass 2 대조용)

- 작성: Claude Code(통합 작성자), 2026-12-15. Gemini Pass 1 결과를 보기 전에 썼다.
- 범위: X(Codex, `feature/resfit-live-evaluation`)와 Y(Claude Code, `review-fixes`)를 통합한 `rby1_resfit/` 코드. 근거와 채택 이유는 `docs/merge/plan.md`에 있다.
- 검증: 단위 테스트(149개, 이후 추가 테스트 포함)와 완료 기준 1~10 mock 종단 검사 통과(`docs/merge/verify_result.md`). **실로봇, 실제 카메라, 실제 π0.5 가중치로는 아무것도 확인하지 않았다.**

## 1. 영역별 판단

| 영역 | "문제 없음"이라고 본 것 (근거) | 알고 있는 약점·미확인 |
|---|---|---|
| A 행동 공간 | 16D 순서(오른팔 0:7, 왼팔 7:14, 그리퍼 14·15)를 녹화·QA·변환·실행기에서 같은 이름 목록(`data/qa_episodes.py` JOINTS)으로 맞췄다. openpi가 관절만 delta로 바꾸고 출력에서 절대값으로 되돌린다(`rby1-openpi/src/openpi/training/config.py:264-268`). base_only의 송신값 = chunk 행(e2e 3) | 실제 그리퍼 측정값 방향과 범위는 mock으로만 확인했다. 녹화된 action이 리더암 목표인지, 로봇이 실제로 추종한 목표인지는 플러그인 동작에 기대고 있다 |
| B residual 합성 | 실행, actor 손실, target이 모두 `rl/learner.py:139` `_compose` 하나를 쓴다. J⁺는 동결 base 목표 자세에서 계산한다(`executor/kinematics.py:101-124`, DLS). 보정 0이면 송신값이 base와 비트 단위로 같다(e2e 6). 오른팔·그리퍼는 `torch.cat`으로 그대로 둔다 | 클립이 관절공간(`clip_q`)과 안전 모듈(스텝·작업공간)에 이중으로 있다. 안전 모듈이 거부하면 그 스텝은 F8로 끝나므로 학습 신호를 조용히 바꾸지는 않는다고 판단했다 |
| C 학습 | 앙상블 10, 부분집합 2, delayed actor 4, τ 0.005, n-step 3, UTD 4(`configs/rl.yaml`). 자세 오차 z-score 하한(`rl/learner.py`의 POSE_STD_FLOOR), critic 사전학습 구간의 actor 건너뜀 | γ 0.995, actor_lr 5e-6, noise 0.25/1.5는 공식 기본값과 대조했지만 실로봇 규모에 맞는지는 모른다. timeout은 계속 가치 없이 끊는다(`rl/replay.py:62`). 이것이 의도라고 보지만 논문은 명시하지 않는다 |
| D 시연 버퍼 | 사전계산이 온라인과 같은 chunk 위상(k=20, 정렬 시작 기준)과 같은 재파지 게이트를 쓴다(e2e 5, `data/precompute_base_actions.py`) | 시연 관측의 이미지 전처리와 온라인 카메라 전처리가 같은지는 mock 프레임으로만 봤다 |
| E 게이트 | 규칙은 `safety.yaml` gate 하나에서 오고 init.pt와 시작 자세 목록에 묶인다. 다르면 거부(`executor/robot_run.py` `build`) | 히스테리시스 수치(g, d, N)는 미정(null)이다. 커넥터 낙하 감지는 운영자 판정에 기댄다 |
| F 안전 | 송신은 `executor/rby1_env.py`의 `_send` 하나로 모이고 그 앞에서 `safety/checks.py` `check`·`check_reset`을 지난다. 정지는 stream cancel + `cancel_control`(`robot/hold_rby1.py:133-141`), `disconnect`는 정지 경로에 없다(e2e 10 정적 검사). DB 저역통과는 읽기만 하고 5.0이 아니면 시작하지 않는다. hold 1 s는 `build_limb_command(hold_time=...)`로 전달한다. 단계 사슬은 증거 sha256과 기준 재확인으로만 열린다 | cancel_control 뒤 그리퍼 상태와 제어 관리자 상태는 실기 미확인. hold 만료를 실기에서 시험하지 않았다. 리셋 경사 검사의 1e-6 rad 여유와 텔레옵 스텝 한계(`limits.step`)는 Claude가 정한 값이다(`executor/rby1_env.py:200`, `:273`). watchdog 자체 연결이 제어에 주는 영향은 실기 미확인 |
| G 실시간성 | 영상 인코딩은 제어 루프에서 기다리지 않는다(`tools/episode_logger.py`). 스냅숏은 임시 파일 → rename으로 발행하고 실행기가 이력·설정을 대조한다(`executor/exchange.py` `receive`) | 30 Hz 주기 지터, π0.5 추론 지연, rsync 지연은 실측이 없다. chunk 요청 중 정지 시간 < hold 1 s 보장은 timeout 설정에 기대고 실측이 없다 |
| H 데이터 | QA가 mock·모델·왼손 삽입·성공·키 기록·타이밍·sidecar 일치를 검사한다. 변환기는 선택 목록 해시를 남기고 openpi가 다시 검사한다(e2e 1). 옛 지시문 에피소드는 운영자 순서 기록이 있어야 받는다 | 실제 12/15 녹화 데이터로는 돌려 보지 않았다. 변환기(`third_party/lerobot_conversion`)는 공식 경로이지만 우리 QA를 import한다 |
| I 평가 | A/B는 계획 키에 묶이고, 결과를 시행 순서대로 중립 메모로 쓴다. 재개 때 실행 기록과 대조한다. base_only와 eval은 같은 `run_attempt` 경로이고 actor 유무만 다르다 | 판정자 화면에 정책이 드러나지 않는지는 콘솔 출력 검사(e2e 8)뿐이다. 시작 자세의 물리적 일치는 허용 오차 검사에 기댄다 |
| J 운영 | 체크포인트 보존(최신 3 + 25마다 1 + eval 최고 1), 단계 키(코드, safety digest, 보정 ID, π0.5 ID, init sha256), git 없는 기기용 스탬프 | 문서와 CLI의 일치는 README·런북 명령 일부만 실제로 돌려 봤다 |

## 2. 통합 결정 중 근거가 약하다고 보는 것

1. 실행 진입점을 `executor/robot_run.py` 하나로 합치면서 X의 `executor.loop`와 `robot/live.py`를 옮기지 않았다. 기능은 다시 구현했지만 X 쪽 테스트 일부는 같은 형태로 옮기지 못하고 새 테스트로 대신했다.
2. 정지를 `cancel_control`로 정한 것은 사용자 확인(팔이 힘을 잃지 않음)에 기댄다. SDK 문서에는 동작 설명이 한 줄뿐이다(`rby1-sdk/include/rby1-sdk/robot.h:324-329`).
3. 단계 기록은 UPC 로컬 파일(`runs/stage_log.jsonl`)이다. 파일을 지우면 다시 mock부터 해야 하지만, 파일을 손으로 써서 통과를 꾸미는 것은 증거 sha256과 기준 재확인으로만 막는다(증거 파일까지 꾸미면 막지 못한다).
4. 옛 지시문 에피소드에 순서 기록이 없으면 제외하는 것은 Claude의 선택이다(ADR-044).

## 3. 확인하지 못한 것

- 실로봇 동작 전부(정지, hold 만료, 토크 임계, 리셋 경사, 카메라 지연).
- 실제 π0.5 체크포인트의 출력 범위와 추론 시간.
- 옆PC GPU에서 learner 처리 속도와 리셋 시간의 비교(1 에피소드 지연이 실제로 충분한지).
