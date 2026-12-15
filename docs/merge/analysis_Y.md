# 브랜치 Y 분석

> 기록(통합 담당): 분석 에이전트가 첫 명령에서 `git log --oneline -10`을 한 번 실행했다고 보고했다(루브릭 금지 사항). 이후 쓰지 않았고 판단에 쓰지 않았다고 했다. 블라인드가 완전하지 않았을 수 있다.

## 0. 요약
- 강점 1: ResFiT 학습기·버퍼가 논문과 공식 코드에 맞게 구현됐다. REDQ subset min과 actor 앙상블 평균, n-step(timeout도 끊음), 50:50 샘플링, 정규화 통계 저장, 재개 결과의 비트 동일, 원자적 체크포인트 교체, 보존 정책(최신 3 + 25마다 1 + eval 최고 1), 1 에피소드 지연을 모두 테스트로 확인했다 [재현됨].
- 강점 2: 실행 경로가 실장비 지점까지 이어진다. hold가 모든 팔 명령에 실제로 전달되고, 정지 경로는 disconnect 없이 hold_here만 쓴다. residual은 왼팔에만 들어가며 0 init이면 base와 비트 단위로 같다. safety.yaml이 null이면 실행을 거부하고, 단계 키는 safety digest에 묶인다 [재현됨].
- 위험 1: 안전 정지 기록과 단계 강제에 구멍이 있다. 전송 후 거부와 관측 나이 경계가 겹치면 F8이 `not_started`로 버려진다. A/B에서는 그 시행이 재시도된다. 단계 강제는 `--attempts 1`, `--seconds 1`이나 손으로 쓴 로그 한 줄로 통과된다 [재현됨].
- 위험 2: 실장비 정지 유지가 하트비트에 의존하는데, 그 하트비트가 끊기는 경로가 있다. rsync 블로킹 동안이나 예상하지 못한 예외로 프로세스가 끝나면 정지 명령이 만료된다(만료 뒤 동작은 미확인). 또 connect 경로가 로봇 DB에 `set_parameter`를 쓴다(§A 위반) [정적 확인/재현됨].

## 1. 변경 범위
`git diff --stat a24e451`: 38개 파일, +4005/−136.

- **새 파일:** `rby1_resfit/executor/robot_run.py`(869, 실장비 단계 CLI), `executor/rby1_env.py`(229, 실장비 Environment), `executor/operator.py`(98), `executor/exchange.py`(68, rsync/로컬 교환), `rl/learner_service.py`(138, GPU learner 서비스), `rl/retention.py`(50), `robot/hold_rby1.py`(108, hold 전달), `safety/config.py`(192), `configs/safety.yaml`(54, 전부 null), `tools/capture_port_pairs.py`(237), `tests/test_executor.py`(554), `tests/test_tools.py`(237), `patches/rby1-openpi.patch`(374).
- **크게 바뀐 파일:** `tools/pilot_report.py`(+244), `rl/learner.py`(+92, 회전 residual 폭, actor 스냅숏), `robot/mock_rby1.py`(+67), `executor/session.py`(+68, checkpoint 없는 base_only, `load_policy`), `rl/train.py`(+41, `prepare` 분리), `rl/replay.py`(+39), `data/precompute_base_actions.py`(+36), `executor/kinematics.py`(+22), docs 07/08/09/12.
- 공식 레포(rby1-openpi, rby1-lerobot, rby1-sdk, third_party)는 이 diff에서 바뀌지 않았다. rby1-openpi 변경은 `patches/rby1-openpi.patch`와 docs/02 §10에 기록돼 있다 [정적 확인].

## 2. 컴포넌트 표
| # | 컴포넌트 | 상태 | 주요 파일:줄 / 함수 | 진입점(CLI) | 테스트(파일::테스트명) | 강점 한 줄 |
|---|---|---|---|---|---|---|
| 1 | 녹화 래퍼 | 완성 | `rby1_resfit/data/record_with_stages.py:118` validate_options, `:193` check_live_devices, `:232` install_hooks; `data/stage_recorder.py:157-162` 정렬 키 누락 경고 | `python -m rby1_resfit.data.record_with_stages` (`:341` main) | test_record_safety::StartupTests(5), ::OutcomeTests(4) | 장치 확인이 하드웨어 import보다 먼저 실패한다. 래퍼는 send_action을 직접 부르지 않는다 [재현됨] |
| 2 | QA | 완성 | `data/qa_episodes.py:26` validate_episode, `:130` review_episodes; `data/edit_stage_meta.py`, `data/validate_samples.py` | `python -m rby1_resfit.data.qa_episodes` (`:172`) | test_filter::test_explicit_success_only, ::test_corrupt_or_swapped_telemetry | 성공으로 명시한 에피소드만 통과하고, 텔레메트리가 뒤바뀌면 거부한다 [재현됨] |
| 3 | v3→v2.1 변환 | 완성 | `third_party/lerobot_conversion/convert_v3_to_v2.py:254` convert_dataset, `:201` parquet sha256, `:223` resfit_selection.json | 같은 파일 `__main__`(`:293`) | test_filter::test_non_destructive_conversion, ::test_guards_and_incomplete_video | 선택 목록과 parquet 해시를 남기고 원본을 수정하지 않는다 [재현됨] |
| 4 | openpi config | 완성(학습은 실행하지 않음) | `rby1-openpi/src/openpi/training/config.py:231` LeRobotRBY1DataConfig, `:265` make_bool_mask(14,-2), `:656/:689` pi05_rby1_connector(_lora), action_horizon 40; `policies/rby1_policy.py:31/:70`; `training/connector_dataset.py` | `rby1-openpi/scripts/train.py`, `compute_norm_stats.py` | test_filter::test_openpi_guard | 16D(관절 delta 14 + 그리퍼 absolute 2)와 데이터셋 해시 대조가 config에 묶여 있다 [정적 확인] |
| 5 | 서빙(π0.5 ZMQ) | 완성 | `rby1-openpi/src/openpi/serving/zmq_policy_server.py:75,101,107` checkpoint_id; `executor/pi05_client.py:54` Pi05(ping/timeout), `:114` ChunkPolicy | `python -m openpi.serving.zmq_policy_server` (`:173`) | test_pi05_protocol::test_dispatch_with_checkpoint_and_mixed_cameras; test_integration::test_camera_shapes_wire_protocol_and_prefix | 클라이언트·서버 체크포인트 id를 대조하고, 송수신 timeout 합이 max_pause보다 작다(`executor/robot_run.py:667-672`) [재현됨] |
| 6 | 동기 실행기 | 완성(정렬~삽입 구간만) | `executor/episode_runner.py:53-230` collect; `pi05_client.py:114-143`(40 중 20 사용) | `robot_run.py` base_only/zero/train/eval/ab | test_integration::test_applied_action_and_timeout, ::test_limit_stop_after_a_command_is_recorded_as_f8, ::test_system_fault_mid_episode_is_discarded_and_limit_is_f8 | 추론 뒤 다시 관측하고, 전송 전후로 검사하며, 실제로 보낸 명령을 a_exec로 저장한다 [재현됨] |
| 7 | 게이트·단계 판정 | 완성 | `executor/stage_detector.py:11` Rule, `:43-59` update(F2/F4 latch); `episode_runner.py:107-112` 시작 게이트 | (실행기 내부) | test_integration::test_gate_hysteresis_and_failure_latch, ::test_gate_detects_drop_when_empty_threshold_is_set | AND 조건, n_on/n_off 히스테리시스, 낙하 감지(empty)를 갖췄다 [재현됨] |
| 8 | 포트 보정(기록 도구 포함) | 완성 | `tools/capture_port_pairs.py`(SDK 읽기만), `tools/calibrate_port.py`, `executor/kinematics.py:125-144` calibrate, `:47-51` Port.error | `python -m rby1_resfit.tools.capture_port_pairs` (`:183`), `tools.calibrate_port` (`:11`) | test_tools::CaptureToolTests(4); test_integration::test_model_m_body_jacobian_and_axis_sign | 기록 도구가 로봇에 읽기 호출만 하는지 테스트한다 [재현됨] |
| 9 | 시연 a_base 사전계산 | 완성 | `data/precompute_base_actions.py:19-74` convert_episode(정렬 프레임에서 chunk 시작), `:77-131` build | `python -m rby1_resfit.data.precompute_base_actions` (`:134`) | test_integration::test_demo_starts_at_key_and_stops_in_episode (build()는 테스트 없음) | 온라인과 같은 정렬 시작 기준 k=20 위상을 쓴다 [재현됨] |
| 10 | residual 합성 | 완성 | `rl/learner.py:139-151` _compose(LEFT만, clamp clip_q), `:154-170` compose_action, `:269-270` 출력층 0 init; `kinematics.py:101-122` features(DLS J⁺) | (실행기·학습기 공용) | test_rl::test_port_rotation_left_arm_only_and_joint_clipping; test_integration::test_no_correction_zero_init_nonzero_only_left; test_executor::RotationResidualTests(3) | 실행, actor, target이 같은 `_compose`를 쓴다. 회전은 기본 off이고, off일 때 회전 성분은 정확히 0이다 [재현됨] |
| 11 | ResFiT 학습기·버퍼·재개 | 완성 | `rl/learner.py:367-372` _target(randperm subset, amin), `:374-431` update, `:412` actor 앙상블 평균; `rl/replay.py:225-257` sample, `:260-277` mixed_batch; `rl/train.py:77-107` add, `:109-133` save, `:178-182` RNG 복원 | `python -m rby1_resfit.rl.train` (`:223`), `rl.learner_service` (`:119`) | test_rl 16개 전부; test_integration::test_train_resume_identical_and_shadow | 재개 결과가 한 번에 학습한 결과와 같고, optimizer·target·RNG·카운터·통계를 모두 복원한다 [재현됨] |
| 12 | 실장비 Environment 어댑터 | 완성(실장비에서는 실행하지 않음) | `executor/rby1_env.py:76-104` observe/step, `:106-142` stop/keep_holding/hold_now, `:150-178` retreat; `robot/hold_rby1.py:59-102` | robot_run 내부 | test_executor::EnvTests(6), ::HoldCommandTests(2) | 매 스텝 새 로봇 상태를 요구하고(`:80-81`), 30 Hz pace가 늦으면 몰아서 보내지 않고 재동기화한다 [재현됨] |
| 13 | 운영자 키 | 완성 | `executor/operator.py:32` on_key, `:78-88` outcome(s→F8, q→x), `data/key_listener.py` | robot_run 내부 | test_executor::OperatorTests::test_keys, ::test_closed_terminal_is_quit | 키 터미널이 죽으면 watchdog가 비활성으로 바뀐다(`rby1_env.py:68-74`) [재현됨] |
| 14 | 실행 CLI(base_only/train/eval/ab) | 완성 | `executor/robot_run.py:793-865` main, `:623-714` build, `:424-520` stage_train/eval/ab | `python -m rby1_resfit.executor.robot_run {mock-setup,dry,base_only,zero,train,eval,ab}` | test_executor::RobotRunMockTests(3) | 연결 전에 mock/real, allow_real, 승인을 검사한다(`:625-638`) [재현됨] |
| 15 | 안전(safety.yaml·hold 1 s·정지 경로·단계 강제) | 완성(결함 있음, §3·§4) | `safety/config.py:117-192`, `safety/checks.py:59-102`, `robot/hold_rby1.py:67,101`, `robot_run.py:48,71-81` | robot_run 전 단계 | test_executor::SafetyFileTests(4), ::HoldCommandTests::test_hold_time_reaches_every_arm_command; test_integration::test_safety_and_stop_on_exception, ::test_over_insertion_margin_is_an_explicit_limit, ::test_real_requires_matching_flags_and_watchdog | null이면 Incomplete로 거부하고, max_pause ≤ hold − 0.3을 강제한다(`config.py:173-175`) [재현됨] |
| 16 | residual 포함 실시간 전체 작업 | mock만(오프라인 미리보기) | `executor/session.py:100-136` FullTaskPreview(명령 전송 없음) | 없음(어떤 CLI도 호출하지 않음) | test_integration::test_full_task_reset_and_terminal | 게이트 전후 전환 로직이 미리보기에는 있다 [재현됨] |
| 17 | A/B 평가 | 완성 | `tools/ab_assign.py:28` plan, `:172` score, `:216` full; `robot_run.py:478-527` stage_ab | `python -m rby1_resfit.tools.ab_assign` (`:240`), `robot_run ab` | test_ab(6); test_executor::RobotRunMockTests::test_ab_is_blind | 화면과 로그에 정책 이름·결과별 통계를 노출하지 않는다 [재현됨] |
| 18 | 체크포인트 관리 | 완성 | `rl/retention.py:33-50`, `rl/learner_service.py:73-106` _publish(tmp+os.replace, latest.json), `executor/exchange.py`, `robot_run.py:405-421` next_snapshot | `rl.learner_service`, `robot_run train --learner` | test_executor::RetentionTests::test_keep_and_prune, ::ExchangeTests(2), ::CudaTests; test_rl::test_checkpoint_resumes_stats_optimizers_and_schedule | 원자적 교체와 최신 스냅숏 보호(protect=(count,))로 반쯤 쓴 파일을 읽지 않는다 [재현됨] |
| 19 | 로그 | 부분 | `robot_run.py:83-88` stage_log, `:279-280` cycle_log, `learner_service.py:104-105` learner_log, `train.py:112` git rev | robot_run, learner_service | 전용 테스트 없음(RobotRunMockTests가 stage_log를 사용) | 시도마다 reset_s·wait_s·lag·learner_wait_s를 남긴다. 다만 F8 사유와 실행 git/config digest는 기록하지 않는다(B9, B16) [정적 확인] |

## 3. 사양 위반 (§A 기준)
| ID | §A 항목 | 위치 | 내용 | 근거 | 확인 수준 |
|---|---|---|---|---|---|
| V1 | 제어: "로봇 DB 값을 변경하는 코드가 있으면 안 된다" | `rby1_resfit/robot/hold_rby1.py:45`(configure를 override하지 않음), `rby1_resfit/executor/robot_run.py:686` robot.connect() | `Rby1.connect` → `_connect_devices`의 `self.configure()`(`rby1-lerobot/lerobot-robot-rby1/lerobot_robot_rby1/rby1.py:390`) → `set_parameter("joint_position_command.cutoff_frequency","5")`(`rby1.py:441`). SDK `SetParameter`의 write_db 기본값은 true다(`rby1-sdk/include/rby1-sdk/robot.h:479`). 실장비에 연결할 때마다 DB에 쓴다(dry 포함). 값은 5 Hz로 같다. | 스니펫: `HoldRby1.configure is Rby1.configure` → True. 가짜 SDK에서 set_parameter 호출이 기록됨 | [재현됨] |
| V2 | 실행기: "residual을 켠 전체 작업은 동기 실행기로 실행" | `rby1_resfit/executor/robot_run.py:796-816`(서브커맨드는 dry/base_only/zero/train/eval/ab뿐), `executor/episode_runner.py:107-112`(정렬 게이트 이후만 실행), `executor/session.py:100-136` | 집기 → 핸드오버 → 게이트 전환 → residual 삽입으로 이어지는 실시간 실행 경로가 없다. FullTaskPreview는 명령을 보내지 않고, 어떤 CLI도 호출하지 않는다. docs/08 §0이 "12/22 이후로 미룬다"고 기록한다. | 코드 경로 추적 | [정적 확인] |
| V3 | 보상·종료: "안전 정지는 F8로 기록한다(버리지 않음)" | `rby1_resfit/executor/episode_runner.py:186-191`, `:146-153`; `executor/robot_run.py:253-254`, `:500` | 명령을 보낸 뒤 `check`가 Rejected(토크·전류, 작업공간 등)를 내더라도, 189-190행 시점에 `time.monotonic()-stamp ≥ max_age`이면 예외를 다시 올린다. attempt는 이를 `not_started`로 기록하고 에피소드를 저장하지 않는다. 그래서 `healthy()`의 f8 집계와 buffer에서 빠진다. 전송 후 "invalid residual"(153)도 같은 경로를 탄다. A/B는 `not_started`를 재시도하므로(500) F8 시행이 다른 시행으로 바뀐다. | 스니펫 B: 전송 1회 후 토크 거부 + 시계를 max_age 너머로 진행 → result `not_started`, 파일 없음 | [재현됨](시계 조작으로 race 재현) |
| V4 | 안전·운영: "앞 단계 성공 로그 없이 다음 단계로 갈 수 없어야 한다" | `rby1_resfit/executor/robot_run.py:71-81`, `:806`, `:813`, `:816`, `:844`, `:850` | (a) stage_log는 평범한 JSONL이고 `passed()`는 stage·passed·key 일치만 본다. key(safety digest, 보정 id, π0.5 id, mock)는 모두 알 수 있는 값이라, 한 줄을 써 넣거나 `--stage-log`로 다른 파일을 가리키면 train이 열린다. (b) `--seconds`, `--attempts`에 하한이 없다. `require()`는 기록된 frames/valid를 검사하지 않는다. 그래서 dry 1 s, base_only 1회, zero 1회로 다음 단계가 열린다. | 스니펫 A(손으로 쓴 한 줄로 `require("train")` 통과); `rby1_resfit/tests/test_executor.py::RobotRunMockTests::test_ab_is_blind`(536-541)가 정확히 `--seconds 1`, `--attempts 1`로 ab까지 연다 | [재현됨] |

## 4. 버그
| ID | 심각도 | 영역 | 위치 | 문제 | 근거 | 확인 수준 |
|---|---|---|---|---|---|---|
| B1 | P1 | F, G | `rby1_resfit/executor/robot_run.py:445-452`(after), `:405-421`(next_snapshot), `:169-171`; `executor/exchange.py:25,36,47` | 정지 명령 재전송(`keep_holding`)은 `ctx.wait()`에서만 일어난다. 시도 직후 `after()`의 `exchange.sync`, 그리고 'r'(hold_now) 직후의 `next_snapshot`(sync + latest) → `check_actor`/`load_policy` → 첫 π0.5 추론은 재전송 없이 블로킹한다. rsync `--timeout=10`은 I/O 무응답 timeout이고 ssh 접속 timeout은 지정하지 않았다. 이 구간이 stop_hold_time(가정 5 s)을 넘으면 정지 명령이 만료된다. 만료 뒤 동작은 docs/08 §2-3에 [미확인]으로 남아 있다. | 코드 경로 | 블로킹은 [정적 확인], 만료 결과는 [의심] |
| B2 | P1 | F, I | = V3 | 전송 후 안전 거부가 F8이 아니라 `not_started`로 버려지고, A/B에서는 재시도된다. 무리하게 미는 residual의 실패가 통계에서 빠진다. | 스니펫 B | [재현됨] |
| B3 | P1 | F | = V4 | 단계 기준을 CLI 인자로 약화할 수 있고 로그 위조로 우회할 수 있다. | 스니펫 A, test_ab_is_blind | [재현됨] |
| B4 | P1 | F | `rby1_resfit/executor/robot_run.py:248-255`, `:856-858`; `executor/episode_runner.py:117,182,196` | attempt는 SystemFault/TimeoutError/ConnectionError/Rejected만 잡는다. RuntimeError, ValueError(`"stale post-action observation"` 등), 카메라·SDK 예외, KeyboardInterrupt는 collect의 `finally env.stop()`과 main의 `finally hold_now()`를 거친 뒤 프로세스를 끝낸다. cycle_log 줄, stage_log 기록, F8 처리, 운영자 대기가 모두 없다. 프로세스가 끝나면 재전송할 주체가 없어 정지 명령은 stop_hold_time 뒤 만료된다. 규칙 "정지 → F8 → 로그 → 운영자 대기" 위반. | 코드 경로 | [정적 확인] |
| B5 | P2 | F | = V1 | connect가 `set_parameter`(write_db=true)를 호출한다. 값이 같아 동작 변화는 없지만 DB에 쓴다. | 스니펫 D | [재현됨] |
| B6 | P2 | F | `rby1_resfit/executor/rby1_env.py:95-104`; `executor/episode_runner.py:174` | 소프트웨어 정지 키 's'를 명령 전송 뒤에 확인한다(`send_action` 99 → `operator.outcome()` 104). 's'가 이미 눌린 상태에서도 다음 명령 1개가 나간다. chunk 추론 중(최대 max_pause)에는 키를 보지 않는다. 규칙 "정지 항목이 걸리면 그 스텝 명령은 보내지 않는다" 위반. | 스니펫 C: 시도 전 's' → 전이 1개 저장 후 F8 | [재현됨] |
| B7 | P2 | F | `rby1_resfit/executor/rby1_env.py:180-183`, `:212-225` | 리셋 명령이 `safety.check`를 거치지 않는다. `ready()`는 plugin `move_to_ready_pose`(토르소·머리 포함 전신, 제어 중이면 `cancel_control` 후 1 s 대기; `rby1-lerobot/lerobot-robot-rby1/lerobot_robot_rby1/rby1.py:460-494`)를 호출한다. teleop은 토크·전류만 확인하고 `robot.send_action`(225)을 호출한다. 작업공간·step·over_insertion은 검사하지 않는다. 규칙의 예외는 녹화 래퍼(data/)뿐이다. | grep(rby1_resfit 안의 `send_action` 호출은 `rby1_env.py:99,225`만) | [정적 확인] |
| B8 | P2 | F, J | `rby1_resfit/executor/robot_run.py:634-638`, `:685-686`, `:810` | dry는 `--real`과 `allow_real` 없이 실장비에 접속한다(서보 켜짐, 그리퍼 호밍, V1의 DB 쓰기). `--mock`을 빠뜨리면 기본이 실접속이다. 규칙 "기본 mock, 실로봇은 CLI와 config 둘 다"와 다르다. docs/08 §0(`docs/08_safety.md:14`)은 dry를 "연결, 관측만"으로 정의해 문서 자체가 규칙과 어긋난다. | 코드 | [정적 확인] |
| B9 | P2 | J | `rby1_resfit/executor/episode_runner.py:166-170`, `:186-192`; `rl/replay.py:54-181`; `executor/robot_run.py:513` | F8 사유(torque/current, workspace, step 중 무엇인지)를 버린다. cycle_log에는 `failure_code: F8`만 남고, ab_runs.csv의 safety_events는 빈칸이다. `docs/09_operations_runbook.md:85`는 운영자가 채운다고 하지만 근거로 쓸 기록이 없다. docs/10의 안전 이벤트 집계를 만들 수 없다. | 코드 | [정적 확인] |
| B10 | P2 | G | `rby1_resfit/executor/rby1_env.py:29`, `:76-93` | 관측 시각을 "호출 시작 − 1/30 s"로 가정하고, 카메라 프레임의 실제 시각은 쓰지 않는다. 카메라 지연이 더 크면 신선도를 과소평가한다. 반대로 max_age 가정값 0.05(`configs/safety.yaml:26`)에서 0.033을 이미 써서 여유가 약 17 ms뿐이다. observe와 FK 시간만으로도 정상 스텝이 SystemFault(x)가 될 수 있다. | 코드 + safety.yaml 주석 가정값 | [의심] |
| B11 | P3 | F | `rby1_resfit/safety/checks.py:65-102` | 검사 순서가 규칙과 다르다. 추종(78)이 토크·전류(81)·작업공간(86)보다 앞에 있다. residual clip은 `episode_runner.py:146-153`에 있고, 데드맨은 전송 뒤에 본다. 모두 reject이므로 차이는 사유 라벨뿐이다. | 코드 | [정적 확인] |
| B12 | P3 | F | docs/08 §1 #2, #3-5 ↔ `rby1_resfit/safety/checks.py:65-66`, `:74-77` | 문서는 stale 스텝을 건너뛰고 3회 연속이면 정지, 관절 한계 등은 clip + 기록이라고 적는다. 코드는 즉시 SystemFault/Rejected를 낸다. 문서와 코드가 다르다. | 대조 | [정적 확인] |
| B13 | P3 | C | `rby1_resfit/rl/replay.py:54-181`; `rl/learner.py:313,367,374`; `rl/train.py:77` | 버퍼 보조 필드 `residual_on`, `step`이 없다(규칙). 학습 단계 함수 docstring 첫 줄에 Alg1 줄 번호가 없다(`replay.py:260` mixed_batch에만 있음). | 코드 | [정적 확인] |
| B14 | P3 | J | `rby1_resfit/executor/kinematics.py:11`, `executor/rby1_env.py:29-30`, `executor/robot_run.py:802-803`, `data/precompute_base_actions.py:141-142`, `rl/learner.py:23-87`, `rl/train.py:21-27`, `rl/learner_service.py:55` | DLS λ, CAMERA_AGE, GRIP_CATCH, π0.5 host/port 기본값, 보존 정책이 코드에 하드코딩돼 있다. LearnerConfig/Schedule은 rl.yaml 값을 기본값으로 중복 보유한다("configs 한 곳" 규칙과 다름). | 코드 | [정적 확인] |
| B15 | P3 | E | `rby1_resfit/executor/episode_runner.py:107-110` | 시작 게이트 n_on(3) 관측을 pace 없이 연속으로 읽는다. 히스테리시스가 3틱(100 ms)이 아니라 연속 관측 3회의 시간만 본다. 그 사이 로봇 상태가 갱신되지 않으면 `SystemFault("no fresh robot state")`(`rby1_env.py:80-81`) → x가 된다. | 코드 | [의심] |
| B16 | P3 | J | `rby1_resfit/executor/robot_run.py:645-646`, `:279-280` | 실행 로그(cycle_log, stage_log)에 git 해시와 rl.yaml digest가 없다. stdout 출력뿐이다. 학습 ckpt에는 git rev가 있다(`rl/train.py:112`). | 코드 | [정적 확인] |
| B17 | P3 | F | `rby1_resfit/executor/robot_run.py:51`, `:850` | zero 통과 기준이 `max_residual_q < 1e-6`이다. §A는 비트 동일이다. 실제 합성은 정확히 0이므로(테스트) 현재 결과는 같지만, 기준이 비트 동일보다 느슨하다. | 코드 + test_integration::test_no_correction_zero_init_nonzero_only_left | [정적 확인] |
| B18 | P3 | F | `rby1_resfit/safety/config.py:65-66` | 승인 판정은 approved_by/approved_date가 비어 있지 않은지만 본다. 날짜 형식은 검증하지 않는다. | 코드 | [정적 확인] |

## 5. 구현 선택 수치
(공식 코드 경로는 `third_party/residual-offpolicy-rl/` 기준이고, config는 `resfit/rl_finetuning/config/` 아래에 있다.)

| 수치 | 값 | 위치 | 논문/공식 코드 값(위치) | 평가 |
|---|---|---|---|---|
| action_scale | xyz [0.002, 0.002, 0.003] m/스텝(포트 좌표, 비누적) | `rby1_resfit/configs/rl.yaml:3` | 0.1(정규화 행동, `residual_td3.py:97`), README 0.2(`README.md:105`) | 단위가 달라 직접 비교할 수 없다. 2–3 mm는 삽입 정밀 보정 범위로 보수적이다 |
| clip_q | 0.02 rad | `rl.yaml:4` | 없음 | 왼팔 관절 보정 상한이다. 합성 뒤 clamp하고 학습도 같은 함수를 쓴다 |
| γ | 0.995 | `rl.yaml:5` | 기본 0.99(`rlpd.py:151`), README 0.995(`README.md:98`) | README 실험값과 같다 |
| hidden / embed | 1024 / 128 | `rl.yaml:6-7` | 1024(`rlpd.py:42`) / 128(`rlpd.py:40`) | 같다 |
| Q 앙상블 / subset | 10 / 2 | `rl.yaml:8-9` | 10(`rlpd.py:48`) / 2(`rlpd.py:58`) | 같다 |
| policy delay | 4 | `rl.yaml:10` | 4/1 = 4(`resfit/rl_finetuning/scripts/train_residual_td3.py:1025`), 논문 2–8 | 같다 |
| τ | 0.005 | `rl.yaml:11` | 0.005(`residual_td3.py:95`), 논문 0.005 | 같다 |
| actor_lr / critic_lr | 5e-6 / 1e-4 | `rl.yaml:12-13` | 1e-6 / 1e-4(`residual_td3.py:93-94`), rl_finetuning README 5e-6(`resfit/rl_finetuning/README.md:78`) | README 값과 같다 |
| target noise / clip | 0.25 / 1.5(단위 공간 [-1,1]) | `rl.yaml:14-15`, `rl/learner.py:339-348` | stddev 0.05(`residual_td3.py:67-68`) / stddev_clip 0.3(`rlpd.py:102`) | 공식보다 약 5배 크다. clip 1.5는 출력 clamp ±1 때문에 사실상 작동하지 않는다. 근거를 적은 문서는 찾지 못했다 |
| 탐색 노이즈 | N(0, 0.25) 단위 공간 | `rl.yaml:16`, `learner.py:331-332` | 0.05(`residual_td3.py:67`), README 0.025/0.05 | 공식보다 크다. 대신 action_scale이 mm 단위라 절대량은 작다 |
| warmup 노이즈 | U(±0.5) 단위 공간 | `rl.yaml:17`, `learner.py:328` | random_action_noise_scale 0.2(`residual_td3.py:56`), README 0.05(`resfit/rl_finetuning/README.md:75`) | Alg.1의 U(±scale) 형태와 같고 값은 더 크다 |
| batch / n-step / capacity | 256 / 3 / 200000 | `rl.yaml:24-26` | 256(`rlpd.py:146`) / 3(`rlpd.py:165`, README 5) / 200000(`rlpd.py:147`) | 같다 |
| UTD | 4 | `rl.yaml:27` | 4(`rlpd.py:154`), 논문 "UTD>1, 4로 충분" | 같다 |
| learning_starts | 3000 스텝 | `rl.yaml:28` | 10000(`rlpd.py:148`) | 실장비 예산에 맞춰 줄였다. 에피소드당 약 450스텝이면 약 7회 warmup |
| critic warmup | 5000 critic-only 업데이트 | `rl.yaml:29`, `rl/train.py:96-101` | 10000(`residual_td3.py:49`) | 절반이다. learning_starts 도달 시 한 에피소드 처리에 몰려 learner 대기가 길어진다(§7) |
| gradient clipping | 없음 | `rl/learner.py:374-431`(clip 호출 없음) | critic/actor 1.0(`rlpd.py:115-116`) | 공식 코드와 다르다. 근거를 적은 문서는 찾지 못했다 |
| 정규화 floor | state std 0.1, action range 0.05, pose std 1 mm/0.01 rad | `learner.py:19`, `:128-135` | min_state_std 0.1, min_action_range 0.1(`residual_td3.py:21-22`) | action range floor가 공식의 절반이다 |
| 시각 인코더 / 증강 | 왼손목 1대 84×84, 얕은 ViT, random shift pad 4 | `learner.py:173-205` | ViT depth 1/embed 128, RandomShiftsAug pad 4(rlpd 설정) | 증강은 같다. 카메라 입력은 1대로 줄였다 |
| DLS λ | 0.01 | `executor/kinematics.py:11` | 없음 | 특이점 근처 감쇠다. 하드코딩되어 있다(B14) |
| hold / stop_minimum / stop_hold | null(주석 1 s / 0.5 / 5) | `configs/safety.yaml:46-49`; 실행 시 `0 < hold ≤ 2.0` 요구(`rby1_env.py:68-74`) | §A 1 s, plugin 기본 600 s(`rby1-lerobot/lerobot-robot-rby1/lerobot_robot_rby1/command_builders.py:40`) | 1 s를 고정하지 않고 (0, 2]를 허용한다. 600 s는 watchdog가 막는다 |
| max_pause | null, ≤ hold − 0.3 강제 | `safety/config.py:173-175` | 없음 | 추론 정지가 hold 안에 끝나도록 보장한다 |
| max_age | null(가정 0.05) | `safety.yaml:26` | 없음 | CAMERA_AGE 0.033을 빼면 여유가 작다(B10) |
| 게이트 | close 0.3, opened 0.7, near 0.05 m, far 0.08 m, n_on 3, n_off 5 | `executor/stage_detector.py:11`, `safety.yaml:31-37` | 없음 | 히스테리시스 폭은 적절하다. 실제 값은 pilot_report 후보로 정한다 |
| T_max | null(가정 450 = 15 s) | `safety.yaml:38` | 없음 | 정렬~삽입 구간 기준으로 무난하다 |
| reset | retreat 0.03 m, 0.01 m/s, ready 5 s(가정) | `safety.yaml:52-54` | ready minimum_time 5.0(`rby1.py:462`) | — |
| 보존 | 최신 3 + 25마다 1 + eval 최고 1 | `rl/retention.py:33-38`, `learner_service.py:55` | §A와 같다 | ckpt 1개 약 213 MB(worklog). ckpt와 actor 폴더 모두에 적용한다 |

참고: timeout(F7)은 n-step에서 terminal(discount 0)로 처리한다(`rby1_resfit/rl/replay.py:255`). docs/07 §1, 공식 코드 `done = terminated | truncated`(`train_residual_td3.py:954`)와 같다 [재현됨: test_rl::test_n_step_geometry_and_timeouts_use_actual_end_frame].

## 6. 테스트 커버리지
테스트 96개를 실행했고 모두 통과했다(test_executor 26, test_rl 16, test_integration 17, test_tools 9, test_ab 6, test_async 5, test_pi05_protocol 1, test_record_safety 11, test_filter 5) [재현됨].
- **test_executor:** safety.yaml이 null이면 거부, digest는 승인 필드를 제외, learner 한계 일치(SafetyFile). 키 처리(Operator). hold_time이 모든 팔 명령에 전달됨(HoldCommand, spy). Env의 step/stop/heartbeat, retreat, teleop 그리퍼 인계와 과부하 정지(Env). F8 최종, relabel(Confirm). rsync 명령 형태(Exchange). 보존(Retention). CUDA 요구(Cuda). 회전 off 기본(RotationResidual). real 단계 연결 전 거부, 단계 순서와 mock 흐름, A/B 블라인드(RobotRunMock).
- **test_rl:** 원자적 저장, 무효 아카이브 거부, n-step과 timeout, FIFO, 50:50 샘플링, 왼팔 전용 합성, warmup/explore/eval 모드, 정규화, critic warmup·delay·Polyak, REDQ subset min, actor 평균, target smoothing, 재개.
- **test_integration:** 시연 정렬 시작과 종료, 게이트, 전송 후 한계 → F8, 중간 SystemFault → 폐기, over_insertion, 실행 행동 저장, 예외 시 정지, real 플래그와 watchdog, 0 init 비트 동일, 재개 동일, FullTaskPreview.
- **test_tools / test_record_safety / test_filter / test_ab / test_async / test_pi05_protocol:** 각각 포트 기록 도구와 pilot 후보, 녹화 래퍼의 fail-closed와 키 처리, QA·변환·openpi 가드, A/B 배정·집계, async 클라이언트, ZMQ 프로토콜을 검증한다.
- **테스트가 없거나 약한 부분:**
  - `precompute_base_actions.build()`(convert_episode만 테스트).
  - `learner_service.main`.
  - 실제 rsync(ssh) 경로(명령 문자열만 검사).
  - `MockHoldRby1`이 `hold_here`/`hold_target`/`_send_command`를 override하므로(`rby1_resfit/robot/mock_rby1.py:92,153,179-182`) mock 흐름은 실제 SDK 명령 빌더 경로를 타지 않는다. hold 전달은 spy 테스트 하나로만 확인한다.
  - V3 race, 's' 1명령 지연, 예상하지 못한 예외 처리(B4), 단계 기준 하한에 대한 테스트가 없다.
  - 로그(19)는 전용 테스트가 없다.
  - live evaluation(16)은 오프라인 미리보기만 테스트한다.

## 7. 실장비 연결 시 위험 (구체적 시나리오 → 결과)
1. **train 중 learner PC 네트워크가 느리거나 ssh 접속이 걸린다.** `after()`나 `next_snapshot`의 rsync가 5 s 넘게 블로킹한다 → 그동안 정지 명령을 다시 보내지 않아 stop_hold_time 뒤 만료된다. 왼손이 커넥터를 쥐고 포트 근처에 있는 상태에서 만료 뒤 동작은 미확인이다(B1).
2. **시도 중 카메라 또는 SDK가 예상하지 못한 예외를 낸다.** hold_now 후 프로세스가 끝난다 → 기록 없이 종료되고 약 5 s 뒤 정지 명령이 만료된다. 운영자는 EMO에만 의존한다(B4).
3. **전송 직후 토크 초과가 나고, 같은 스텝에서 관측 나이가 max_age 경계를 넘는다.** F8 대신 `not_started`가 된다 → base_only/zero의 F8=0 기준을 통과하고, A/B에서는 같은 시행을 다시 한다. 과도한 residual이 평가에서 숨는다(V3).
4. **'t' 리셋.** 3 cm 후퇴 뒤 `move_to_ready_pose`가 토르소·머리를 포함한 전신을 5 s 동안 움직인다. 제어 중이면 `cancel_control` 후 1 s 동안 무명령 상태가 된다 → 보드와의 충돌이나 팔 처짐을 안전 검사가 막지 않는다(B7).
5. **dry를 실행하면서 `--mock`을 빠뜨리거나, 그리퍼에 커넥터를 쥔 채 어떤 단계든 시작한다.** connect가 서보를 켜고 그리퍼를 호밍한다 → 커넥터가 떨어진다. 또 DB에 cutoff 파라미터를 쓴다(B8, V1).
6. **운영자가 위험을 보고 's'를 누른다.** 다음 명령 1개가 더 나간다(약 33 ms 뒤 정지). chunk 추론 중에 누르면 추론이 끝날 때까지(최대 max_pause) 반응하지 않는다(B6).
7. **max_age를 0.05로 정한다.** CAMERA_AGE 0.033 + observe·FK 시간 때문에 정상 스텝에서도 SystemFault(x)가 잦아질 수 있다. 무효 시도가 늘어 base_only 기준(system_faults=0)을 통과하기 어렵다(B10).
8. **learning_starts(3000) 도달 에피소드.** 5000 critic-only 업데이트에 UTD 4 업데이트가 더해지고, 매 에피소드 213 MB ckpt를 저장한다 → learner가 리셋보다 느려 `next_snapshot` 대기가 생긴다. 이때는 keep_holding으로 정지 유지를 이어 간다. GPU 속도에 따라 대기가 수 분이 될 수 있다 [의심].

## 8. 확인하지 못한 것과 이유
- **실장비 동작:** hold 만료 뒤 제어기 거동, `cancel_control` 뒤 팔 상태, 그리퍼 호밍, 실제 30 Hz 주기 유지. 로봇 접속 명령은 금지되어 있다.
- **GPU learner의 실제 업데이트 속도와 ckpt 저장 시간:** 이 PC에서는 CUDA learner를 실행하지 않았다.
- **실제 rsync/ssh 교환과 timeout 거동:** 네트워크 접속 금지.
- **π0.5 실제 추론 지연과 openpi 학습·norm stats 계산:** 서버와 모델을 실행하지 않았다.
- **카메라 프레임 실제 지연(B10의 크기):** 실장비가 필요하다.
- **V3 race의 실제 발생 빈도:** 시계 조작으로 경로만 재현했다. 실제 확률은 observe·FK 시간과 max_age 값에 달려 있다.
- **docs/09·10의 운영 절차 전체(영상 ID 기입 등)와 코드의 일치 여부:** 일부만 대조했다(`docs/09_operations_runbook.md:85` ab_runs.csv 수기 항목은 확인함).
