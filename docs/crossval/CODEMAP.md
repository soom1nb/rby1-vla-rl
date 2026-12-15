# 코드 지도 (교차검증용)

- 대상: `integration/final` 브랜치의 `rby1_resfit/` 패키지. 공식 레포(`rby1-openpi`, `rby1-lerobot`, `rby1-sdk`, `third_party/*`)는 읽기 전용 참조다. 단, `rby1-openpi`에는 RB-Y1 config와 데이터 검증이 추가돼 있다(`docs/02` §10).
- 기기: [UPC] 로봇 탑재 PC는 실행기와 녹화를 맡는다. [옆PC] GPU PC는 π0.5 ZMQ 서버와 learner를 맡는다. [GPU서버]는 π0.5 파인튜닝을 한다.
- 16D 행동: 오른팔 `0:7`, 왼팔 `7:14`, 그리퍼 `14`(오른쪽)·`15`(왼쪽). 그리퍼 1은 열림이다. SDK 관절 벡터는 26D이고 오른팔 `q[10:17]`, 왼팔 `q[17:24]`다(`executor/kinematics.py`).

## 1. 데이터 흐름

```
[UPC] data/record_with_stages.py ─(lerobot-record 래핑, 키 a/1/0/e/q, 토크·전류 sidecar)→ LeRobot v3 + <root>_resfit_meta/
      data/stage_recorder.py, data/recording_keys.py, robot/recording_rby1.py, data/validate_samples.py
[개발PC] data/qa_episodes.py ─(검수, 지시문 통일)→ third_party/lerobot_conversion/convert_v3_to_v2.py ─→ v2.1 + meta/resfit_selection.json
[GPU서버] rby1-openpi: compute_norm_stats.py, train.py (config pi05_rby1_connector*, connector_dataset.verify_dataset)
[옆PC] rby1-openpi zmq_policy_server.py ←ZMQ→ executor/pi05_client.py (Pi05, ChunkPolicy: 40행 chunk 중 k=20행 실행 후 재요청)
[개발PC/옆PC] data/precompute_base_actions.py ─(동결 π0.5에 시연 관측 재생, 온라인과 같은 chunk 위상)→ demos/*.npz
              rl/train.py ─→ init.pt (출력층 0, 시연 해시·정렬 규칙·포트 보정 ID 묶음)
[UPC] executor/robot_run.py (유일한 실행 진입점)
        ├ safety/config.py (safety.yaml 로드, null·placeholder 거부, 승인자 필수)
        ├ StageLog: mock → dry → base_only → zero → train/eval/ab/full 단계 순서 강제(runs/stage_log.jsonl)
        ├ executor/rby1_env.py (Rby1Env: 관측, 리셋, 텔레옵, 송신 전 안전 검사) → robot/hold_rby1.py (HoldRby1: hold 1 s, cancel_control 정지)
        ├ safety/watchdog.py (별도 프로세스: 정지 키·heartbeat·부하 감시)
        ├ executor/session.py run_attempt → executor/episode_runner.py collect (한 시도: chunk → residual 합성 → check → 송신)
        ├ executor/stage_detector.py (정렬 게이트: 오른손 열림 ∧ 왼손 닫힘 ∧ 포트 근접, 재파지 단계 0→3)
        ├ executor/exchange.py (learner 폴더와 rsync, 스냅숏 수신 max_lag=1)
        ├ executor/evaluation.py (blind A/B scores.csv 기록, 전체 작업 full.csv)
        └ tools/episode_logger.py (시도별 front·left 영상), tools/sample_starts.py (시작 자세 목록 검사)
[옆PC] rl/learner_service.py ─(online/*.npz 감시, 업데이트, actor 스냅숏 발행, retention)→ rl/learner.py, rl/replay.py, rl/retention.py
```

## 2. 모듈별 역할과 핵심 함수

| 파일 | 역할 | 볼 곳 |
|---|---|---|
| `safety/checks.py` | 송신 전 검사. 위반은 `Rejected`(F8), 시스템 결함은 `SystemFault`(무효, `Rejected`의 하위 클래스) | `Limits`, `check`, `check_reset` |
| `safety/config.py` | `safety.yaml` → `Safety`(hold, reset, stages, residual, gate rule). digest | `load_safety`, `require_approval` |
| `safety/watchdog.py` | spawn 프로세스(자체 읽기 전용 연결). 정지 키·heartbeat 상실·부하 초과 시 cancel_control | `_monitor`, `Watchdog` |
| `robot/hold_rby1.py` | lerobot `Rby1` 상속. 팔 명령을 `build_limb_command(hold_time=1.0)`로 보냄. DB 저역통과는 읽기만 | `HoldRby1._send_arms`, `cancel`, `configure` |
| `executor/rby1_env.py` | 실행기 환경. 관측 신선도, 리셋 경사(관절공간 저속), 텔레옵 리셋, 정지 | `Rby1Env.step`, `move_joints`, `ready`, `retreat`, `teleop_until_start`, `stop` |
| `executor/episode_runner.py` | 시도 루프. a_base(chunk 행) + residual → `compose_action` → `check` → 송신. F8/무효/결과 기록 | `collect` |
| `executor/session.py` | actor 스냅숏 로드, base_only 정책, 전체 작업 미리보기 | `load_policy`, `run_attempt` |
| `executor/stage_detector.py` | 히스테리시스 게이트. `require_regrasp`면 재파지 단계를 거쳐야 켬 | `Rule`, `StageDetector.update` |
| `executor/kinematics.py` | SDK 동역학 모델로 FK·자코비안, 포트 좌표계(`Port`), 보정 | `ModelM`, `Port`, `calibrate` |
| `executor/pi05_client.py` | openpi ZMQ 클라이언트, 체크포인트 ID 확인, chunk 스케줄 | `Pi05.ping`, `Pi05.__call__`, `ChunkPolicy.action` |
| `executor/robot_run.py` | CLI, 단계 사슬, 시도·리셋·판정 루프, 학습/평가/A/B/전체 작업 | `build`, `StageLog`, `attempt`, `stage_train`, `stage_ab` |
| `executor/exchange.py` | learner 폴더 동기화, 스냅숏 검증(설정·이력 대조) | `Exchange.receive`, `sync`, `latest` |
| `executor/evaluation.py` | A/B 결과를 계획 CSV에 순서대로, 중립 메모로 | `BlindSchedule`, `export_full` |
| `rl/learner.py` | TD3 계열 ResFiT: critic 앙상블(LayerNorm), 부분집합 min target, delayed actor, smoothing, Polyak. 포트 좌표 Δ → J⁺ 합성 | `LearnerConfig`, `compose_action`, `Learner.update` |
| `rl/replay.py` | 정렬 구간 전이, n-step, 오프라인:온라인 혼합 배치 | `Episode`, `Replay`, `mixed_batch` |
| `rl/train.py` | 시연 해시·온라인 이력 대조, 재개 시 버퍼 재구성 | `Trainer`, `prepare`, `ingest`, `train` |
| `rl/learner_service.py` | 옆PC 상시 learner. CUDA 필수. 스냅숏 원자적 발행 | `Service.poll` |
| `rl/retention.py` | 최신 3 + 25 에피소드마다 1 + eval 최고 1 | `keep`, `prune` |
| `data/record_with_stages.py` | 녹화 래퍼. 실장비는 `--stage.mock=false --stage.confirm_real=true` 필요 | `validate_options`, `install_hooks`, `main` |
| `data/stage_recorder.py` | 에피소드별 단계 표시·토크 sidecar 기록 | `StageRecorder` |
| `data/qa_episodes.py` | 검수(실장비·Model M 1.2·왼손 삽입·성공·키 기록·타이밍), 지시문 통일 | `validate_episode`, `review_episodes` |
| `data/precompute_base_actions.py` | 시연 a_base 사전계산 | `convert_episode`, `build` |
| `tools/ab_assign.py` | blind 배정(`plan`), 공개 후 집계(`score`), 전체 작업 집계(`full`) | `plan`, `score` |
| `tools/sample_starts.py` | 학습/평가 시작 자세 목록, 첫 명령 전 수동 리셋 확인 | `build`, `StartCheck` |
| `tools/capture_port_pairs.py`, `tools/calibrate_port.py` | 포트 보정 쌍 기록(읽기 전용 연결)과 계산 | `PairCapture`, `calibrate` |
| `tools/deploy_stamp.py` | git 없는 UPC용 코드 버전 스탬프 | `write`, `stamped_version` |
| `tools/mock_pi05_server.py` | openpi 공식 ZMQ 서버 클래스 + 가짜 정책 | `FakePolicy` |
| `e2e.py` | 완료 기준 1~10 mock 종단 검사 | `item1`…`item10` |

## 3. 설정 파일

| 파일 | 내용 |
|---|---|
| `configs/safety.yaml` | 한계, 작업공간, 토크·전류 임계, hold_time 1.0 고정, 리셋 속도, gate 규칙, 단계 통과 기준(`stages`), residual 한계, 승인자. 미정 값은 null |
| `configs/robot.yaml` | 주소, 카메라, `task_prompt`(최종 지시문), `legacy_task_prompts`, `executor.allow_real` |
| `configs/rl.yaml` | learner 하이퍼파라미터 |

## 4. 테스트

- 단위: `rby1_resfit/tests/test_*.py`(149개 이상). `./verify.sh`가 단위 테스트, smoke, `python -m rby1_resfit.e2e all`을 차례로 돌린다.
- 결과: `docs/merge/verify_result.md`(Pass 1에서는 읽지 않는다).
