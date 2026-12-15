# 브랜치 X 분석

## 0. 요약
- 강점 1: 로봇으로 나가는 관절·그리퍼 명령의 경로가 하나뿐이다(`collect` → `check` → `Live.step`). hold 1 s가 실제 명령 헤더까지 전달된다. 정지 경로는 `cancel_control`만 쓰고 전원 차단이나 플러그인 `disconnect()`를 부르지 않는다. `safety.yaml`에 빈 값이 있으면 실행을 거부한다[재현됨].
- 강점 2: ResFiT 학습기의 핵심이 맞다. 실행, actor 손실, target이 합성 함수 하나(`_compose`)를 공유한다. REDQ는 target에서 부분집합 min, actor에서 전체 평균을 쓴다. n-step은 에피소드 끝에서 끊긴다. 재개 시 optimizer, target, RNG, 카운터, 정규화 통계를 복원한다. 보정 0이면 명령이 base와 비트 단위로 같다[재현됨]. 테스트 65개가 모두 통과한다[재현됨].
- 위험 1: 이 브랜치가 작업과 지시문을 §A와 다른 "왼손→오른손→왼손 재파지"로 바꿨다(ADR-027). 그래서 QA, 녹화, 실행기가 §A 지시문 데이터를 거부한다. §A 작업 순서에서는 전체 작업 게이트가 켜지지 않는다[재현됨]. 단계 강제, 체크포인트 보존 정책, 옆 PC learner와 1 에피소드 지연도 구현하지 않았다.
- 위험 2: 명령 직후에 감지된 watchdog 부하 한계나 운영자 정지가 F8로 저장되지 않고 무효(x)로 버려진다[재현됨]. 또 `Live` 명령 동역학(minimum_time 1/30 s, 가속 ×1)이 시연 녹화(0.07 s, ×30)와 설계 문서의 결정과 다르다.

## 1. 변경 범위
`git diff --stat a24e451` 결과: 40개 파일, +2347/−133.
- **새 파일(14개)**:
  - 실행기·평가: `rby1_resfit/executor/loop.py`(478), `rby1_resfit/robot/live.py`(281), `rby1_resfit/executor/evaluation.py`(225)
  - 안전: `rby1_resfit/safety/config.py`(136), `rby1_resfit/safety/watchdog.py`(107), `rby1_resfit/configs/safety.yaml`(38)
  - 도구: `rby1_resfit/tools/sample_starts.py`(176), `rby1_resfit/tools/episode_logger.py`(98), `rby1_resfit/tools/record_pairs.py`(86), `rby1_resfit/tools/setup_cameras.py`(44)
  - 운영자 키: `rby1_resfit/executor/operator_keys.py`(68)
  - 테스트: `rby1_resfit/tests/test_evaluation_flow.py`(129)
  - 문서: `docs/14_live_rl.md`, `docs/15_evaluation.md`
- **크게 바뀐 파일**:
  - `executor/episode_runner.py`(+157 근처): 전체 작업 모드, 정렬 진입 시 청크 리셋, 운영자 종료(`EndAttempt`), 영상 기록, 시작 자세 검사를 추가했다. deadman 필드를 삭제했다.
  - `data/precompute_base_actions.py`(+62): 정렬 규칙 경계를 검토하고 manifest에 `alignment_rule`을 기록한다.
  - `executor/session.py`(52)
  - `executor/stage_detector.py`(+18): 재파지 3단계를 추가했다.
  - `configs/robot.yaml`: 지시문을 교체했다.
  - `safety/checks.py`: deadman 검사를 삭제했다.
  - 문서: `docs/00`, `04`, `05`, `08`, `09`, `12`(ADR-027)
- 공식 레포(`rby1-openpi`, `rby1-lerobot`, `rby1-sdk`, `third_party`)는 a24e451 이후 변경이 없다. connector config와 변환기 수정은 공통 조상에 이미 있으며 `docs/02_repo_survey.md` §10에 기록돼 있다.

## 2. 컴포넌트 표
| # | 컴포넌트 | 상태 | 주요 파일:줄 / 함수 | 진입점(CLI) | 테스트(파일::테스트명) | 강점 한 줄 |
|---|---|---|---|---|---|---|
| 1 | 녹화 래퍼 | 완성 | `data/record_with_stages.py:232` `install_hooks`, `:341` `main`; `data/stage_recorder.py:232` `on_key`; `robot/recording_rby1.py:67` `send_action` | `python -m rby1_resfit.data.record_with_stages --stage.mode=full\|align_only --stage.mock=… [--stage.confirm_real=true]` | `test_record_safety.py::StartupTests::test_fail_closed_before_importing_hardware`, `::test_recorded_command_follows_plugin_clip`, `OutcomeTests::test_align_only_gate_skips_setup_and_preserves_indices` | 클립 후 실제 전송한 목표를 action으로 기록한다. 실장비는 `mock=false`와 `confirm_real=true`를 모두 요구한다 |
| 2 | QA | 완성 | `data/qa_episodes.py:136` `review_episodes`, `:32` `validate_episode`; `data/validate_samples.py:10,57` | `python -m rby1_resfit.data.qa_episodes --source …` | `test_filter.py::TestFilter::test_explicit_success_only`, `::test_corrupt_or_swapped_telemetry` | 명시적 성공, Model M 1.2, q26 사이드카 일치, 30 Hz 주기를 검사한다 |
| 3 | v3→v2.1 변환 | 완성 | `third_party/lerobot_conversion/convert_v3_to_v2.py:37`(QA 재사용), `:201`(parquet sha256), `:223` `resfit_selection.json` | `python third_party/lerobot_conversion/convert_v3_to_v2.py --source … --destination …` | `test_filter.py::TestFilter::test_non_destructive_conversion`, `::test_guards_and_incomplete_video` | 원본 ID 매핑과 파일 해시를 남긴다 |
| 4 | openpi config | 완성 | `rby1-openpi/src/openpi/training/config.py:656` `pi05_rby1_connector`, `:264-269` delta 마스크(14 delta + 2 absolute), `:611-617` repo 검사; `training/connector_dataset.py:23` `verify_dataset`; `training/data_loader.py:252-255` | openpi `scripts/train.py pi05_rby1_connector` | `test_filter.py::TestFilter::test_openpi_guard` | 선정 목록 해시와 norm stats를 묶어 다른 선정 목록의 통계를 쓰지 못하게 한다 |
| 5 | 서빙(ZMQ) | 완성 | `rby1-openpi/src/openpi/serving/zmq_policy_server.py:100-128`; `executor/pi05_client.py:54` `Pi05`, `:114` `ChunkPolicy` | `python rby1-openpi/src/openpi/serving/zmq_policy_server.py --config-name … --checkpoint-dir …` | `test_pi05_protocol.py::ProtocolTest::test_dispatch_with_checkpoint_and_mixed_cameras`, `test_integration.py::Integration::test_camera_shapes_wire_protocol_and_prefix` | 체크포인트 ID를 왕복 검증한다. 사설 IP만 허용하고 송수신 timeout이 있다 |
| 6 | 동기 실행기 | 완성 | `executor/episode_runner.py:57` `collect`; `pi05_client.py:128-143`(40개 중 0~19 사용, k=20); `executor/loop.py:177` `_execute` | `python -m rby1_resfit.executor.loop --mode …` | `test_integration.py::Integration::test_applied_action_and_timeout`, `::test_limit_stop_after_a_command_is_recorded_as_f8`, `::test_system_fault_mid_episode_is_discarded_and_limit_is_f8` | 매 스텝 관측한다. 추론 뒤 관측이 오래됐으면 다시 관측하고 검사한다. 블렌딩은 없다 |
| 7 | 게이트·단계 판정 | 부분 | `executor/stage_detector.py:36` `StageDetector`, `:53-64` 재파지 3단계, `:65-74` ON/OFF 히스테리시스 | 실행기와 사전계산 내부 | `test_integration.py::Integration::test_gate_hysteresis_and_failure_latch`, `::test_gate_detects_drop_when_empty_threshold_is_set`, `::test_full_task_reset_and_terminal` | 게이트는 인과적이고 실패를 래치한다. F2(낙하)와 F4(이탈)를 구분한다. 다만 전체 작업 단계는 §A와 다른 작업 순서(S2)를 가정한다 |
| 8 | 포트 보정(기록 도구 포함) | 완성 | `executor/kinematics.py:109` `calibrate`, `:28` `Port`(URDF·damping 해시 ID), `:101` `features`; `tools/record_pairs.py:41` `capture`(읽기 전용); `tools/calibrate_port.py:11` | `python -m rby1_resfit.tools.record_pairs --read-device --output …`, `python -m rby1_resfit.tools.calibrate_port pairs.npz port.npz` | `test_integration.py::Integration::test_model_m_body_jacobian_and_axis_sign`(`record_pairs` 테스트는 없음) | 체결 방향을 측정 쌍으로 구하고 2 mm 분산 검사를 한다. ID에 URDF와 damping 값이 들어간다 |
| 9 | 시연 a_base 사전계산 | 완성 | `data/precompute_base_actions.py:19` `convert_episode`, `:84` `build` | `python -m rby1_resfit.data.precompute_base_actions --root … --output … --calibration … --checkpoint-id … [--safety]` | `test_integration.py::Integration::test_demo_starts_at_key_and_stops_in_episode` | 정렬 표시 프레임부터 20스텝마다 청크를 요청하고 마지막 프레임은 종료 관측으로 쓴다. manifest를 마지막에 쓴다 |
| 10 | residual 합성 | 완성 | `rl/learner.py:111-117` `_compose`, `:120` `compose_action`; `episode_runner.py:200-207` 누수 검사 | – | `test_rl.py::LearnerTests::test_port_rotation_left_arm_only_and_joint_clipping`, `test_integration.py::Integration::test_no_correction_zero_init_nonzero_only_left` | 실행, actor, target이 같은 함수를 쓴다. 왼팔 7관절에만 더하며 런타임에서도 누수를 다시 검사한다 |
| 11 | ResFiT 학습기·버퍼·재개 | 완성 | `rl/learner.py:219` `Learner`, `:331` `_target`, `:338` `update`; `rl/replay.py:173` `Replay`, `:245` `mixed_batch`; `rl/train.py:42` `Trainer`, `:140` `train` | `python -m rby1_resfit.rl.train --demos … --online … --output … [--resume …]` | `test_rl.py::LearnerTests::test_redq_min_subset_and_target_action_at_next_geometry`, `::test_actor_mean_and_clipped_target_smoothing`, `::test_checkpoint_resumes_stats_optimizers_and_schedule`, `ReplayTests::test_n_step_geometry_and_timeouts_use_actual_end_frame`, `test_integration.py::Integration::test_train_resume_identical_and_shadow` | 재개 결과가 연속 학습과 같다(테스트로 확인). 시연·온라인 해시와 순서를 대조한다 |
| 12 | 실장비 Environment 어댑터 | 부분 | `robot/live.py:180` `Live`, `:132` `Hardware`, `:106` `devices`, `:18` `build_command` | `loop --real` / `--dry` | 없음 | SDK 경로가 끝까지 있다. 전송 전후로 watchdog과 신선도를 검사한다. 다만 테스트도 mock 실행도 없다 |
| 13 | 운영자 키 | 완성 | `executor/operator_keys.py:9` `Operator`; `data/key_listener.py:16` | `loop --real` 내부(r/1/0/코드/x/s/q) | `test_evaluation_flow.py::EvaluationFlow::test_operator_early_failure_codes` | 시도마다 판정이 하나뿐이다. SSH가 끊기면 `q`로 처리하고 watchdog을 중단시킨다 |
| 14 | 실행 CLI(base_only/train/eval/ab) | 완성 | `executor/loop.py:430` `parser`; `executor/evaluation.py:191`; `tools/ab_assign.py:240`; `executor/run.py:152`(smoke/shadow) | `python -m rby1_resfit.executor.loop --mode base_only\|train\|eval\|blind [--full-task] [--real\|--dry]` | `test_evaluation_flow.py::EvaluationFlow::test_pair_resume_and_video`, `test_integration.py::Integration::test_smoke` | 기본은 mock이고 mock 자산과 현장 자산을 섞으면 거부한다. 실장비는 TTY를 요구한다 |
| 15 | 안전(safety.yaml·hold 1 s·정지·단계 강제) | 부분 | `safety/config.py:52` `Site.load`; `safety/checks.py:59` `check`; `safety/watchdog.py:14` `_monitor`, `:53` `Watchdog`; `robot/live.py:45`(hold 1.0), `:269` `stop` | `loop --real`(`--safety` 필수) | `test_integration.py::Integration::test_safety_and_stop_on_exception`, `::test_real_requires_matching_flags_and_watchdog`, `::test_over_insertion_margin_is_an_explicit_limit`(`Site.load`, `Watchdog`, `Live.stop`는 테스트 없음) | 빈 값이나 placeholder는 거부한다. 독립 프로세스가 토크·전류·heartbeat를 감시한다. 단계 강제(S3)는 없다 |
| 16 | residual 포함 실시간 전체 작업 | 부분 | `loop.py:59` `FullMock`; `episode_runner.py:149-151`, `:169-182`(게이트 ON 시 청크 재요청) | `loop --mode eval --full-task` | `test_evaluation_flow.py::EvaluationFlow::test_full_task_requires_stage_review` | 게이트가 켜지는 스텝에 새 청크를 요청하고 residual을 켠다. §A 작업 순서에서는 게이트가 켜지지 않는다(S2) |
| 17 | A/B 평가 | 완성 | `tools/ab_assign.py:28` `plan`, `:172` `score`; `executor/evaluation.py:38` `BlindSchedule`; `tools/sample_starts.py:45` `build`, `:136` `StartCheck` | `python -m rby1_resfit.executor.evaluation plan …`, `loop --mode blind …`, `python -m rby1_resfit.tools.ab_assign score …` | `test_ab.py`(6개), `test_evaluation_flow.py::EvaluationFlow::test_pair_resume_and_video`, `::test_starts_exclude_training_and_require_manual_match` | 쌍 단위로 배정하고 증거와 대조해 재개한다. 학습 시작 자세를 제외한다. base와 residual은 `mode`만 다르다 |
| 18 | 체크포인트 관리 | 부분 | `rl/train.py:107-132` `Trainer.save`(임시 파일 → `hardlink_to`), `:195-196`(10 에피소드마다), `executor/loop.py:408-413`(시도마다) | `rl.train`, `loop --mode train` | `test_rl.py::LearnerTests::test_checkpoint_resumes_stats_optimizers_and_schedule` | 새 이름으로 원자적으로 게시한다. 보존 정책과 eval 최고 체크포인트는 없다(S5) |
| 19 | 로그 | 완성 | `tools/episode_logger.py:15` `EpisodeVideo`(비블로킹 큐); `loop.py:319-341,392-396,421`(result/summary/timing.npz); `train.py:110-123`(git 해시·RNG) | `loop` 내부 | `test_evaluation_flow.py::EvaluationFlow::test_pair_resume_and_video`(영상 프레임 수 대조) | 시도별 영상과 프레임 색인, 시각·토크 trace, 시드, actor 버전을 기록한다. git 해시는 체크포인트에만 남는다 |

## 3. 사양 위반 (§A 기준)
| ID | §A 항목 | 위치 | 내용 | 근거 | 확인 수준 |
|---|---|---|---|---|---|
| S1 | 태스크·언어 지시문 | `rby1_resfit/configs/robot.yaml:7`, `data/qa_episodes.py:149-150`, `data/record_with_stages.py:346-347`, `executor/loop.py:118-120` | §A의 순서(오른손이 집어 왼손에 건넴)와 지시문 `pick up the connector, hand it over to the other hand, and insert it into the port`를 ADR-027의 "왼손 최초 파지 → 오른손 헤드 파지 → 왼손 재파지"와 긴 새 지시문으로 바꿨다. §A 지시문으로 녹화한 시연은 QA에서 전부 제외된다. 녹화 래퍼와 실행기도 그 지시문을 거부한다. 심각도 P1 | `git diff a24e451 -- rby1_resfit/configs/robot.yaml`, `docs/12_decisions.md` ADR-027 | 정적 확인 |
| S2 | 게이트 자동 판정 / 전체 작업 | `executor/stage_detector.py:53-64` | 전체 작업 게이트가 "왼손만 쥠 → 오른손만 쥠 → 왼손 재파지"를 순서대로 기다린다. §A 순서(오른손 집기 → 왼손 인계)에서는 phase 1에서 멈춰 residual이 켜지지 않는다. 그러면 residual 포함 전체 작업 평가가 base 단독과 같아진다. 심각도 P1 | 스니펫 `X_snippets/s5_gate_spec_task.py`: §A 순서는 `gate on at None, phase 1`, 브랜치 순서는 37스텝에 ON | 재현됨 |
| S3 | 단계 강제(dry → base_only → 보정 0 real → train) | `executor/loop.py:177-203`, `:430-467` | 앞 단계 성공 로그를 읽거나 쓰는 코드가 없다. `allow_real: true`와 `--real`만 있으면 처음부터 `--mode train`(warmup 무작위 residual)으로 실행된다. `--dry`도 결과를 출력만 하고 기록하지 않는다(`loop.py:254-266`, `473-474`). 심각도 P1 | `grep`으로 단계·성공 로그 관련 코드를 찾지 못했다 | 정적 확인 |
| S4 | learner는 옆 PC GPU, 늦으면 직전 체크포인트로 진행(1 에피소드 지연) | `executor/loop.py:403-420`, `:200` | learner가 실행기 프로세스 안에서 시도 사이에 동기로 학습한다(`trainer.add`). `torch.set_num_threads(1)`이고 `--device` 기본값은 cpu다. 지연 허용 경로가 없다. `docs/07_resfit_rl_design.md:122-126`(옆 PC learner, 지연 허용)과도 다르다. 심각도 P1 | 개발 PC CPU 1스레드에서 기본 설정 1.25 s/update다. critic warmup 5000회는 약 104분, 300스텝 에피소드 × UTD 4는 약 25분이다(`X_snippets/s4_update_cost.py`) | 재현됨(비용), 정적 확인(구조) |
| S5 | 체크포인트 보존(최신 3 + 25 에피소드마다 1 + eval 최고 1) | `executor/loop.py:408-413`, `rl/train.py:195-196` | 시도마다 새 `.pt`를 만들고 삭제하는 코드가 없다(`unlink`, `remove` grep 결과 없음). eval 성능을 추적하지 않는다. 기본 설정 learner 하나가 약 107 MB다. 심각도 P2 | `X_snippets/s2_zero_and_ckpt.py` 출력 `106.6 MB` | 재현됨(크기), 정적 확인(정책 부재) |
| S6 | 안전 정지는 F8(보상 0)로 기록하고 버리지 않음 | `robot/live.py:243-255` | 명령 전송 직후 `watchdog.require()`나 사후 `observe()`에서 부하 한계(watchdog status −1) 또는 운영자 `s`·`x`가 감지되면 `SystemFault`로 바뀐다. 그러면 시도가 무효(x)가 되고 저장되지 않으며 세션이 예외로 끝난다. 같은 사건이라도 감지 시점에 따라 F8이 되기도 하고 x가 되기도 한다. 심각도 P1(B1) | `X_snippets/s1_watchdog_trip.py`: 전송 직후 → `SystemFault: Partial arm/gripper write`, 관측 대기 중 → `SystemFault: No valid post-command observation`, 관측 완료 후 → `F8` 저장 | 재현됨 |
| S7 | 로봇 DB 값을 변경하는 코드 금지 | `data/record_with_stages.py:271`(`RecordingRby1(cfg)`) → `rby1-lerobot/lerobot-robot-rby1/lerobot_robot_rby1/rby1.py:390` `configure()` → `:441` `set_parameter("joint_position_command.cutoff_frequency", "5")` | `rby1_resfit` 자체에는 `set_parameter`가 없다. 하지만 녹화 래퍼가 lerobot record의 플러그인 `connect()`를 그대로 실행하므로 DB에 5 Hz를 쓴다. 값은 목표 5 Hz와 같다. 공통 조상부터 있던 동작이다. 심각도 P2 | 소스 추적 | 정적 확인 |
| S8 | 회전 보정은 config 플래그, 기본 off | `rl/learner.py:232`(actor 출력 3), `configs/rl.yaml` | 회전 보정 플래그가 없다. 출력이 병진 3D뿐이라 "off이면 회전 성분 0"은 구조적으로 보장되지만 켤 방법이 없다. 심각도 P3 | 코드 | 정적 확인 |

§A의 나머지 항목은 충족한다.
- 16D 순서와 delta/absolute 구분: `config.py:264-269`, `rby1_policy.py:30-39`
- chunk 40에서 20스텝 사용: `pi05_client.py:16,138-140`
- 카메라 3대: `pi05_client.py:11`
- 가중치 동결과 ID 검증: `zmq_policy_server.py:107`
- position 모드, 30 Hz: `live.py:44`, `loop.py:116`
- hold 1 s: `live.py:45` → `command_builders.py:238`
- 동기 실행기: `episode_runner.py:146-286`
- 왼팔 7관절 보정: `learner.py:115-117`
- 비트 단위 동일: 아래 §4 확인 내역
- 게이트 3조건: `stage_detector.py:66`
- 정렬 조건 확인 후 시작: `episode_runner.py:138-143`
- 1/0 입력: `operator_keys.py:28-33`
- 시스템 결함은 무효 처리: `episode_runner.py:183-184,287-288`
- safety.yaml 필수와 placeholder 거부: `config.py:21-29`, 스니펫 s3 [재현됨]
- 토크·전류 기반 힘 제한: `checks.py:80-84`, `watchdog.py:34-43`
- 정지 키 `s`: `operator_keys.py:20-25`

## 4. 버그
| ID | 심각도 | 영역 | 위치 | 문제 | 근거 | 확인 수준 |
|---|---|---|---|---|---|---|
| B1 | P1 | F, C | `robot/live.py:242-255`, `executor/loop.py:377-379` | watchdog 부하 한계나 운영자 정지를 명령 직후(전송 → 그리퍼 쓰기 → 사후 관측 구간)에 감지하면 `Rejected`를 `SystemFault`로 바꾼다. 카메라 새 프레임을 기다리는 `observe()` 구간이 한 주기의 큰 부분을 차지하므로 상당수의 안전 정지가 x로 버려질 수 있다. 그러면 과도하게 미는 residual이 버퍼에 들어가지 않는다. `episode_runner.py:133-135` 주석의 의도와 반대다 | S6과 같은 스니펫 | 재현됨 |
| B2 | P1 | A, I | `robot/live.py:39-50` | 실행기 명령이 `minimum_time=1/30`이고 가속 한계는 URDF ×1이다. 시연 녹화는 플러그인 경로라서 `normal_min_time=0.07`(`config_rby1.py:202`)과 가속 ×30(`config_rby1.py:182`, `command_builders.py:300`)을 쓴다. `docs/03_architecture.md:82`(ADR-008)와 `docs/08_safety.md:38`은 "시연과 같은 동역학 유지"라고 적는다. π0.5가 학습하지 않은 저수준 응답에서 실행되므로 base_only 성능이 시연이나 파일럿과 달라질 수 있고 추종 오차 F8도 늘 수 있다 | 코드와 문서 대조 | 정적 확인(차이), 의심(영향) |
| B3 | P1 | C, G | `executor/loop.py:200`, `:406`, `:460` | 학습이 제어 프로세스 안에서 1스레드 CPU로 동기 실행된다(기본 `--device cpu`). 학습이 끝날 때까지 다음 시도를 시작할 수 없다. UPC에 GPU가 없으면 세션 운영이 사실상 불가능하다(S4) | s4 측정 | 재현됨(개발 PC) |
| B4 | P2 | J | `executor/loop.py:408-413` | 시도마다 약 107 MB 체크포인트를 쌓고 정리하지 않는다. 200 에피소드면 약 21 GB이고 `train()`의 10개 단위 저장과 세션 시작 저장이 더해진다(S5) | s2 | 재현됨(크기) |
| B5 | P2 | C | `rl/learner.py:250-251`, `:99-106` | critic 행동 입력을 시연 범위로 정규화하고 `clamp(-1,1)`한다. 범위를 넓히지 않으므로 온라인 base 명령이 시연 범위를 벗어나면 critic 입력이 포화하고 actor 기울기가 0이 된다. 공식 코드는 범위를 `(1+action_scale)`배로 넓힌다(`third_party/residual-offpolicy-rl/resfit/rl_finetuning/utils/normalization.py:71`) | 코드 대조 | 의심(발생 여부) |
| B6 | P2 | J, G | `episode_runner.py:142-143,186-187,221-223`, `loop.py:377-379` | 첫 명령 전 `Rejected`(리셋 자세가 게이트 불충족, 시작 자세 허용 오차 초과, 첫 제안 한계 초과)가 루프 밖까지 전파돼 세션 전체가 끝난다. train 모드는 재시작할 때마다 리플레이를 다시 만들고 `start_*.pt`(약 107 MB)를 새로 쓴다(`loop.py:140-148`) | 코드 | 정적 확인 |
| B7 | P2 | D | `data/precompute_base_actions.py:28,46,117`, `episode_runner.py:138-145` | 시연 구간과 청크 위상은 보조자 키 프레임에서 시작하고, 온라인은 자동 게이트 ON에서 시작한다. 최대 15프레임(메모가 있으면 그 이상) 어긋날 수 있다. "온라인과 같은 chunk 스케줄"이 일부만 성립한다 | 코드 | 정적 확인 |
| B8 | P2 | A, F | `robot/live.py:165-168` | 그리퍼 정규화에 `safety.yaml`의 `open_rad`/`closed_rad`를 쓰고 [0,1] 밖이면 `SystemFault`를 낸다. 플러그인은 연결할 때마다 원점 복귀로 범위를 다시 정하고 값을 clip한다(`gripper.py:147-148,210`). 세션이 달라 값이 어긋나면 상태가 시연 분포와 달라지거나, 완전히 열린 오른손의 엔코더 잡음만으로 세션이 끝날 수 있다 | 코드 대조 | 의심 |
| B9 | P2 | G | `robot/live.py:63-81` | 플러그인과 달리 그리퍼 USB `latency_timer` 1 ms 설정(`upc.initialize_device`, `gripper.py:60`)을 하지 않는다. 미리 설정돼 있지 않으면 스텝마다 그리퍼 읽기·쓰기에 16 ms씩 걸려 30 Hz를 지키지 못할 수 있다 | 코드 대조 | 의심 |
| B10 | P3 | F | `safety/checks.py:65-102`, `episode_runner.py:200-207` | 검사 순서가 규칙과 다르다. 신선도가 NaN보다 먼저고, 추종 오차와 토크가 작업공간보다 먼저다. residual 검사는 `check()` 전에 한다. 모두 정지로 이어지므로 차이는 기록되는 사유뿐이다 | 코드 | 정적 확인 |
| B11 | P3 | C | `rl/learner.py:338`, `:331`, `rl/train.py:76` | 학습 단계 함수의 docstring 첫 줄에 Alg1 줄 번호가 없다. `replay.py:248`만 있다 | 코드 | 정적 확인 |
| B12 | P3 | C | `rl/replay.py:56-73` | 버퍼 보조 필드 `residual_on`과 `step`이 없다. 현재는 정렬 구간만 저장하므로 실질적인 영향은 없다 | 코드 | 정적 확인 |
| B13 | P3 | J | `rl/learner.py:25-40`, `rl/train.py:24-29`, `executor/loop.py:465-466`, `data/precompute_base_actions.py:159-160`, `robot/live.py:15,45` | 하이퍼파라미터 기본값이 `rl.yaml`과 코드에 중복돼 있다. π0.5 host/port 기본값과 hold 1.0도 코드에 있다. hold는 `safety.yaml`의 값이 1.0인지 확인만 한다(`config.py:82-83`) | 코드 | 정적 확인 |
| B14 | P3 | J | `docs/08_safety.md:27,49-53`, `docs/07_resfit_rl_design.md:122-131` | 문서와 코드가 다르다. 정지 절차는 문서가 "q_meas 목표 hold 명령"인데 코드는 `cancel_control`이다(`live.py:269-281`). 신선도 위반은 문서가 "스텝 건너뜀, 3회 연속 정지"인데 코드는 즉시 `SystemFault`다. learner는 문서가 옆 PC에서 10 에피소드마다 저장하는데 코드는 동기로 시도마다 저장한다 | 대조 | 정적 확인 |
| B15 | P3 | G | `rl/train.py:129-132`, `rl/replay.py:155-158` | `hardlink_to` 전에 `fsync`하지 않는다. 전원이 끊기면 이름은 있지만 내용이 잘린 파일이 남을 수 있다. `evaluation.py:34`는 `fsync`한다 | 코드 | 정적 확인 |
| B16 | P3 | F | `robot/live.py:249`, `safety/checks.py:78` | SDK의 그리퍼 쓰기 함수는 반환값이 없어(`dynamixel_bus.h:136` void) 쓰기 실패를 알 수 없다. 추종 오차 검사도 팔만 하므로 그리퍼가 명령을 따르지 않아도 감지하지 못한다 | 코드 | 정적 확인 |
| B17 | P3 | I | `tools/ab_assign.py:55-59` | A/B 라벨과 정책 배정에 `secrets.SystemRandom`을 써서 seed로 재현할 수 없다. `ab_key.json`(0600)에 보존하며 의도된 설계다 | 코드 | 정적 확인 |

확인했지만 문제가 없는 항목은 다음과 같다.
- 명령 경로: `send_command`, `group_sync_write`, `CommandBuilder`를 쓰는 곳은 `robot/live.py:34-53,236,249`뿐이다. `Live.step`은 `collect`가 `check()`를 통과시킨 뒤에만 호출한다(`episode_runner.py:209-229`).
- hold 1 s: `build_limb_command(..., hold_time=1.0)`(`live.py:45`) → `CommandHeaderBuilder().set_control_hold_time`(`command_builders.py:238`)으로 실제 헤더에 들어간다.
- 정지 경로: `Live.stop`은 `stream.cancel()`과 `cancel_control()`만 부른다. 그리퍼 버스는 건드리지 않는다. `connect_reader`의 `robot.disconnect()`는 SDK gRPC 해제일 뿐이다(`rby1-sdk/src/robot.cpp:748-754`).
- 보정 0: `Learner(LearnerConfig())` eval 200회에서 비트 불일치 0건이다(s2). 누수는 `test_no_correction_zero_init_nonzero_only_left`와 런타임 검사로 확인했다.
- 종료 처리: timeout은 terminal로 처리한다(`replay.py:241`). 공식 코드의 `done = terminated | truncated`(`train_residual_td3.py:954`)와 문서(`replay.py:53`)와 같다. F8은 보상 0으로 저장하고 x는 제외한다(`loop.py:381-382`).
- target smoothing은 residual 단위 공간에서 하고 clamp한 뒤 합성한다(`learner.py:306-311`).

## 5. 구현 선택 수치
| 수치 | 값 | 위치 | 논문/공식 코드 값(위치) | 평가 |
|---|---|---|---|---|
| action_scale | XYZ 2/2/3 mm(포트 좌표) | `configs/rl.yaml:3` | 0.1(정규화 관절 공간, `residual_td3.py:97`) | 공간이 달라 직접 비교할 수 없다. 시연 오차 p90 후보(`precompute:133`, 1~5 mm로 clip)를 제시한다 |
| clip_q | 0.02 rad | `rl.yaml:4` | 없음 | J⁺ 특이점 보호. 안전 승인값과 같아야 실행된다(`config.py:131-136`) |
| γ | 0.995 | `rl.yaml:5` | 코드 0.99(`rlpd.py:151`), 논문 III-C는 명시 없음 | 30 Hz 장구간 희소 보상에 맞춘 값으로 타당하다 |
| n-step | 3 | `rl.yaml:20` | 3(논문 III-C, `rlpd.py:165`) | 같다 |
| UTD | 4 | `rl.yaml:22` | 4(`rlpd.py:154`), 논문 >1 | 같다 |
| Q 앙상블 / 부분집합 | 10 / 2 | `rl.yaml:8-9` | 10 / 2(`rlpd.py:48,58`) | 같다 |
| actor 지연 | 4 | `rl.yaml:10` | 논문 2~8, 코드 4:1 | 같다 |
| τ | 0.005 | `rl.yaml:11` | 0.005(논문, `residual_td3.py:95`) | 같다 |
| actor / critic lr | 5e-6 / 1e-4 | `rl.yaml:12-13` | 1e-6 / 1e-4(`residual_td3.py:93-94`) | actor가 5배다. `docs/02` §6-3의 실행 스크립트 범위(1e-6~5e-6) 상한이다 |
| target noise / clip | 0.25 / 1.5 × scale | `rl.yaml:14-15` | σ 0.05, clip 0.3(정규화 공간; scale 0.1 대비 0.5×, 3×)(`residual_td3.py:67`, `rlpd.py:102`) | 상대 크기가 공식 코드의 절반이다. clip 1.5는 6σ라 사실상 걸리지 않는다 |
| 탐색 noise | 0.25 × scale | `rl.yaml:16` | 0.05(scale 대비 0.5×) | 보수적이다 |
| warmup 노이즈 | U(±0.5 × scale) | `rl.yaml:17` | U(±0.2) 정규화(scale 대비 2×, `residual_td3.py:56`) | 실로봇이라 작게 잡았다. 타당하다 |
| batch / 오프라인 비율 | 256 / 50:50 | `rl.yaml:19`, `replay.py:245-257` | 256 / 0.5(`rlpd.py:146,159`) | 같다 |
| buffer | 200k | `rl.yaml:21` | 200k(`rlpd.py:147`) | 같다 |
| learning_starts | 3000 스텝 | `rl.yaml:23` | 10k(`rlpd.py:148`) | 실로봇 예산에 맞춰 줄였다. 문서에 근거가 있다(`docs/07` §5) |
| critic warmup | 5000 update | `rl.yaml:24` | 10k(`residual_td3.py:49`) | 절반이다. 문서에 근거가 있다 |
| hidden / embed | 1024 / 128 | `rl.yaml:6-7` | 1024 / 128(`rlpd.py:42,16`) | 같다. CPU 비용이 크다(B3) |
| 정규화 하한 | state σ ≥ 0.1, 행동 반폭 ≥ 0.05, 자세 σ ≥ 1 mm / 0.01 rad | `learner.py:103-107,19` | `min_state_std` 0.1, `min_action_range` 0.1(`residual_td3.py:21-22`), 범위 ×(1+scale) 확장(`normalization.py:71`) | 비슷하다. 범위를 넓히지 않는다(B5) |
| RL 카메라 | 왼손목 84×84 하나 | `replay.py:18`, `pi05_client.py:34-36` | 작업에 따라 2~3대(`residual_td3.py:171-177`) | 선택이다. 전면 영상이 없어 포트 상대 위치는 자세 오차 입력에 의존한다 |
| DLS damping | 0.01 | `kinematics.py:11` | 없음 | 캘리브레이션 ID에 포함돼 바뀌면 재보정을 강제한다 |
| 게이트 기본값 | close 0.3, opened 0.7, near 5 cm, far 8 cm, n_on 3, n_off 5 | `stage_detector.py:12-17` | 없음 | 실장비에서는 `safety.yaml`의 `rule`이 필수다(`config.py:97-103`) |
| T_max | 450 스텝(15 s) | `loop.py:458` | 없음 | `safety.yaml`의 `max_steps`를 넘을 수 없다 |
| 시간 여유 | 2·timeout < max_pause < 0.7 s, max_age ≤ max_pause | `config.py:111-117` | 없음 | hold 1 s − 0.3 s 규칙을 코드로 강제한다 |
| 명령 minimum_time / 가속 | 1/30 s / URDF ×1 | `live.py:43-49` | 플러그인 0.07 s / ×30(`config_rby1.py:202,182`) | 시연과 다르다(B2) |
| watchdog 주기 | 5 ms | `watchdog.py:22` | 없음 | 적절하다 |
| 키·자동 경계 허용 차 | 15 프레임 | `precompute_base_actions.py:117`, `sample_starts.py:70` | 없음 | 선택이다 |

## 6. 테스트 커버리지
테스트 8개 모듈 65개를 실행했고 모두 통과했다(`.venv`, 모듈별 unittest) [재현됨].

| 파일 | 개수 | 검증 내용 |
|---|---|---|
| `test_rl.py` | 16 | NPZ 원자 저장과 형식 검사, 유효 에피소드 조건, n-step 형상과 timeout 종료, FIFO와 초과 길이, 50:50 샘플링 셋업 일치, 포트 회전·왼팔 전용·관절 clip, act 모드, 시연 정규화, critic warmup·지연·Polyak·인코더, 왼팔 자코비안 0일 때 기울기, REDQ subset·다음 시점 기하, actor 전체 평균·target smoothing, 체크포인트 재개(통계·optimizer·스케줄), critic 헤드 skip, 잘못된 설정 |
| `test_integration.py` | 17 | 자코비안 유한차분과 포트 축 부호, 카메라·프로토콜·k=20, 시연 시작 키, 게이트 히스테리시스·낙하, 첫 명령 이후 한계는 F8, 도중 시스템 결함은 폐기, over_insertion, 적용 행동과 timeout, 예외 시 정지, real 플래그와 watchdog 일치, 위험 피드백이 성공보다 우선, 다른 체크포인트·평가 데이터 버퍼 차단, 보정 0과 왼팔 전용, 학습 재개 동일성·shadow, 전체 작업 리셋, smoke |
| `test_record_safety.py` | 11 | 녹화 래퍼의 안전 기동 차단, 시리얼과 실장비 opt-in, 장치 확인 순서, 재개 시 혼합 거부, 클립된 명령 기록, 성공 확정 조건, 정렬 전용 인덱스, 리셋과 수동 검수, 파일럿 임계 후보 |
| `test_filter.py` | 5 | QA의 명시 성공, 망가지거나 뒤바뀐 텔레메트리, 원본을 보존하는 변환, 불완전한 영상, openpi 데이터 검사 |
| `test_ab.py` | 6 | 순서와 정체의 독립 무작위화와 비공개, 학습 seed 겹침 거부, 결과 입력 전 공개 차단, 분모 분리, 무효 처리, 전체 작업 단계 분모 |
| `test_evaluation_flow.py` | 4 | mock 블라인드 쌍 재개와 영상 프레임 일치, 전체 작업 판정 요구, 조기 실패 코드, 시작 자세 학습 제외와 수동 일치 |
| `test_async.py` | 5 | 비동기 클라이언트 핸드셰이크·정리·원격 결과 검사(lerobot-async-rby1 경로) |
| `test_pi05_protocol.py` | 1 | ZMQ 서버 체크포인트 ID와 카메라 디스패치 |

테스트가 없는 부분은 다음과 같다.
- 12번 컴포넌트 전체: `robot/live.py`의 `Live`, `Hardware`, `devices`, `build_command`, `capture_rgb`, `attach_bus`
- 15번 일부: `safety/config.py`의 `Site.load`(스니펫 s3로만 확인), `safety/watchdog.py`
- `executor/loop.py`의 `--real`/`--dry` 경로와 `dry_check`, `_equipment`의 현장 분기
- 8번의 `tools/record_pairs.py`의 `capture`, `tools/setup_cameras.py`
- 13번 `Operator`의 `start`/`finish` 대기 흐름(키 매핑만 테스트)

## 7. 실장비 연결 시 위험
1. **커넥터가 포트에 걸려 관절 토크가 튄다.** watchdog이 사후 관측 대기 중에 감지하면 `SystemFault`가 되고, 그 시도는 저장되지 않은 채 세션이 끝난다(B1). 같은 실패가 반복돼도 F8 전이가 버퍼에 들어가지 않으므로 critic이 "세게 미는 보정"에 벌점을 주지 못한다.
2. **실행기 명령이 시연과 다른 minimum_time과 가속 한계로 나간다(B2).** π0.5 단독 성공률이 파일럿이나 비동기 실행보다 낮게 나오거나 추종 오차 한계로 F8이 잦을 수 있다. A/B 두 정책은 같은 경로라 비교 자체는 공정하다. 하지만 base 기준선이 시연 조건과 달라진다.
3. **정지 후 동작이 확인되지 않았다.** F8이나 `s`를 누르면 `cancel_control`만 부른다. 취소한 뒤 팔이 제자리를 유지하는지는 `docs/08_safety.md` §3에서도 [미확인]이다. 문서의 "q_meas hold 명령" 절차는 구현하지 않았다. 커넥터가 포트에 반쯤 들어간 상태에서 팔이 처지면 커넥터나 보드가 상할 수 있다.
4. **그리퍼 캘리브레이션 세션이 어긋난다(B8).** 플러그인 원점 복귀 범위와 `safety.local.yaml`의 엔코더 값이 다르면 상태의 그리퍼 값이 이동한다. 그러면 게이트 임계(`close`, `opened`)가 잘못 판정되고 π0.5 입력도 시연과 달라진다. 완전히 열린 오른손에서 값이 1을 넘으면 `SystemFault`로 세션이 끝난다.
5. **learner가 UPC에서 동기로 실행된다(B3, S4).** CPU에서는 첫 critic warmup에 1시간 이상, 이후 시도마다 수십 분을 기다린다. 세션 예산(하루 200 에피소드 목표)을 지킬 수 없다.
6. **단계 강제가 없다(S3).** 운영자가 `init.pt`로 곧바로 `--real --mode train`을 실행하면 dry 관측이나 보정 0 실행으로 지연, 게이트, 한계를 확인하기 전에 무작위 residual(±1/1/1.5 mm)이 실린 명령이 나간다.
7. **§A 작업 순서로 전체 작업 평가를 돌린다(S2).** 게이트가 켜지지 않아 "residual" 결과가 실제로는 base 단독 결과다. 결과표의 `policy=residual` 행이 잘못된 의미를 가진다.
8. **녹화 경로의 플러그인 동작(S7).** 녹화를 시작할 때 DB에 `cutoff_frequency`를 쓴다. 녹화가 끝나면 플러그인 `disconnect()`가 그리퍼 토크와 툴 플랜지 전압을 끈다(`rby1.py:401-412`). 그리퍼에 커넥터가 있으면 떨어질 수 있다. 래퍼는 이를 막지 않는다.
9. **그리퍼 버스 지연(B9).** 같은 부팅에서 플러그인이 `latency_timer`를 설정하지 않았다면 그리퍼 읽기·쓰기만으로 30 Hz 주기를 넘길 수 있다.

## 8. 확인하지 못한 것과 이유
- 실장비 동작은 확인하지 못했다. 대상은 `cancel_control`과 hold 만료 뒤의 팔 동작, 실제 30 Hz 주기와 카메라 동기, watchdog 프로세스의 SDK 연결 시간, 그리퍼 버스 지연이다. 로봇과 외부 장치에 접속하는 것이 금지돼 있다.
- π0.5 실제 추론 지연과 `max_pause < 0.7 s` 조건을 현실적으로 만족하는지는 확인하지 못했다. openpi 환경과 GPU 서버를 실행하지 않았다(별도 환경이고 네트워크 접속이 금지됨).
- UPC 하드웨어(GPU 유무, CPU 성능)는 알 수 없다. B3의 시간은 개발 PC CPU 1스레드에서 측정한 값이다.
- lerobot record가 녹화 래퍼 경로에서 플러그인 `connect()` → `configure()`를 실제로 호출하는지는 소스만 추적했다(S7). 실행하지 않았다.
- `verify.sh` 전체(smoke 포함)는 지시에 따라 기다리지 않았다. 테스트 모듈 8개만 개별 실행했다.
- B5(critic 입력 포화)와 B8(그리퍼 범위)의 실제 발생 여부는 실측 시연 분포가 없어 판단할 수 없다.
