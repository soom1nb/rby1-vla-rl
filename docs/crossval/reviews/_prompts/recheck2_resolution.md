## 5. Recheck 결과(`reviews/gemini_recheck_pass3_20261215.md`)

입력은 이 문서와 `f7ada09..ce96f8d` diff이고, xreview exit 0(무결성 경고 없음)이었다.

- Gemini 결론: 실로봇 RL 진입 **불가**. 새 P0 2건(R-01, R-02)과 §3·§4 미결이 이유다.
- §1 판정(Gemini 기준):
  - 해소 18건: K1 K3 K8 K10 K14 K19 K20 K21 K29 K31 K34 K37 K38 K47 K48 K12 K50 K51 (처음 보고에서 16건으로 잘못 셌다)
  - 부분 해소 8건: K6 K7 K15 K22 K25/26 K28 K42 K44 (처음 보고에서 7건으로 잘못 셌다)
  - 새 결함 2건: K23→R-02, K49→R-04

| ID | Gemini | Claude 판정 | 근거·처리 |
|---|---|---|---|
| R-01 | P0 [의심] | **맞음(Claude가 만든 회귀), 수정** | 감시 프로세스는 한계 정지(-1)나 정지 키(2) 뒤 `cancel_control`을 부르고 끝난다(`watchdog.py:43-53`). 733e44c가 "자식 종료" 검사를 먼저 둬서 정상 한계 정지가 F8이 아니라 무효(x)가 됐다. 순서를 실패(<-1) → 정지(-1, 2) → 자식 종료로 바꿨다. **테스트 미실행** |
| R-02 | P0 | 맞음, P1로 봄, **§6에서 수정** | `cancel()`이 예외를 내면 `except` 안의 `stop()`이 다시 예외를 내서 세션이 끝나고 그 시도의 기록이 빠진다. 로봇은 명령 유지 1 s(ADR-041)로 멈추므로 안전 우회는 아니다. 정지 실패를 기록하고 세션을 유지하는 처리가 필요하다(테스트와 함께) |
| R-03 | P1 [의심] | 결함 아님 | `end_loop()`는 `_resetting = True`로 둔다(`stage_recorder.py:132`). `False`로 바꾸는 것은 다음 녹화의 `start_loop(recording=True)`뿐이다. 리셋 루프가 끝나도 `begin_save()`에서 `_kept`가 유지된다 |
| R-04 | P1 | (1) 맞음, P2로 봄, **§6에서 수정**. (2) 해당 없음 | (1) `ls-files`에 `-z`가 없어 한글 이름의 추적 외 파일이 있으면 해시에 실패한다. 그러면 스탬프로 가거나 `unknown`이 되고, `unknown`이면 실행을 거부한다(안전한 쪽). (2) 서브모듈이 0개다 |
| R-05 | P1 | 결함 아님 | `KeyboardInterrupt`는 `robot_run` `main`의 `finally: ctx.env.stop()`에서 정지한다. 송신이 끊기면 명령 유지 1 s로도 멈춘다 |
| R-06 | P2 | **§6에서 수정** | `close()`에 `kill` 대비가 없다. `observe` 재시도는 최대 한 주기(33 ms)라 heartbeat(`max_pause`)에 영향이 없다 |
| R-07 | P2 | 문구만 차이 | 운영자 성공 우선은 모든 모드에 적용된다(정렬 구간도 같은 규칙). ADR-046 문구는 전체 작업 기준으로 썼다. 게이트 실패의 조기 종료는 기존 설계다 |

§5 반박 3건:
- M3-06: 검증 공백 지적을 받아들인다. dry와 blind 콘솔 전용 테스트가 없다.
- K17: 관측 주기가 SDK 상태 주기를 따른다는 지적이다. [미확인]으로 둔다.
- K45: 타이밍까지 같다는 보장은 없다는 지적을 받아들인다(`zero`는 값만 같은지 검사한다).

Recheck 뒤의 R-01 수정은 다시 recheck하지 않았다.

## 6. Step 3–4 반영(2026-12-15, 테스트 작성·미실행)

회귀 테스트는 `rby1_resfit/tests/crossval_gemini/`의 `test_watchdog_order`, `test_operator_paths`, `test_env_inputs`, `test_offline_tools`다. **하나도 실행하지 않았다.**

| ID | 처리 | 파일 | 테스트(미실행) |
|---|---|---|---|
| R-01 | 26b7690의 순서(실패 → 정지 → 자식 종료) | `safety/watchdog.py` | `test_watchdog_order` |
| R-02 | `_halt`·`_disarm`은 실패를 알리고 문자열로 돌려준다. 리셋은 세션을 유지한다. 시도 중 정지·watchdog 종료가 실패하면 그 시도를 무효(x, system_fault)로, 시도 밖이면 `stop_error`로 남긴다 | `executor/robot_run.py` | `test_operator_paths.HaltDisarm` |
| E-08 | 리셋 그리퍼 목표의 경계를 `gate.close`(pilot_report `g_close`)로 받는다. 값이 없으면 거부한다. g_empty는 쥔 상태와 빈 상태가 모두 g_close 아래라 쓰지 않는다 | `executor/rby1_env.py` | `test_env_inputs.GripThreshold` |
| M3-01 | `escape()`가 CSI·SS3 시퀀스를 끝 바이트까지 버린다. ESC 뒤의 일반 문자(`s` 포함)는 그대로 넘긴다. 0.1 s 입력이 없으면 남은 시퀀스를 버린다 | `data/key_listener.py` | `test_env_inputs.EscapeSequences` |
| M3-03 C2-07 | 95% Wilson 하한으로 순위를 매긴다. 같으면 뒤 스냅샷 | `rl/retention.py` | `test_offline_tools.WilsonRanking`. 기존 동점 테스트는 2/4 대 2/4로 바꿨다 |
| M2-02 | actor 파일 확인을 로봇 접속 전에 한다. `run_attempt`는 actor의 정렬 규칙이 safety.yaml gate와 다르면 거부한다 | `executor/robot_run.py`, `executor/session.py` | `test_operator_paths.PreConnectOrder` |
| F2-13 | dry도 watchdog을 켠다. `s`의 정지 확인을 `watchdog_stop`에 남기고, `False`면 dry 실패다. `s` 없는 watchdog 정지는 system 사건이다 | `executor/robot_run.py`, `executor/rby1_env.py`(`arm(check_only=True)`) | `test_operator_paths.DryVerdict` |
| F2-06 | `TORQUE_CURRENT`, `ZERO_CHECK`를 상수로 공유한다 | `safety/checks.py`, `executor/episode_runner.py` | `test_operator_paths.SharedReasons` |
| K30 F2-04 MB-01 | 접속 전에 "양손 그리퍼가 비어 있는가?"를 묻는다(ADR-047). SDK `GetState`는 전원 검사가 없지만 무전원 값의 유효성은 [미확인] | `executor/robot_run.py` | `PreConnectOrder` |
| K35 G-03 | 실로봇 관측 시각을 가장 오래된 카메라 프레임의 캡처 시각으로 한다(`latest_timestamp` = `perf_counter`, `third_party/lerobot/src/lerobot/cameras/realsense/camera_realsense.py:699,709` [확인됨]) | `executor/rby1_env.py`, `robot/mock_rby1.py` | `test_env_inputs.CameraTime` |
| K24 G-04 | 송신이 `SystemFault`로 실패하면 watchdog을 다시 확인해, watchdog이 멈춘 것이면 F8(Rejected)로 본다. 이중 cancel의 SDK 동작은 여전히 [미확인] | `executor/rby1_env.py` | `test_env_inputs.SendRace` |
| K6 나머지 | 정지 시간 검사에 직전 송신부터의 경과를 넣는다 | `executor/episode_runner.py` | 없음 |
| K7 나머지 | 관측 재시도 중에도 heartbeat를 보낸다 | `executor/rby1_env.py` | 없음 |
| K15 R-07 M2-01 | 전체 작업에서는 게이트 실패를 `notes.gate_failure`로만 남기고, 정렬 이탈·chunk 재설정으로 시도를 끝내지 않는다. 정렬 구간에서는 게이트 실패가 F8과 성공을 덮지 않는다 | `executor/episode_runner.py` | 없음 |
| K27 B-09, K46 I-05 | `safety.yaml` `full_task`(박스 4개, max_steps). 값은 `pilot_report --port` 8번 항목이 계산한다. null이면 실로봇 full 거부 | `safety/config.py`, `configs/safety.yaml`, `tools/pilot_report.py`, `executor/robot_run.py` | `test_offline_tools.FullTaskBox`, `SafetySections` |
| K29 F2-03 | stages 최소값 dry 30 s, base_only 10, zero 10. 작으면 실로봇 거부 | `safety/config.py`, `executor/robot_run.py` | `SafetySections.test_stage_floors` |
| ADR-043 | 1e-6은 명령끼리의 비교라 유지. 텔레옵 스텝은 `reset.teleop_step_rad`(null, [결정 필요]) | `safety/config.py`, `executor/rby1_env.py`, `executor/robot_run.py` | `SafetySections.test_teleop_step_is_its_own_positive_value` |
| noise_clip | 1.5 → 3.0(공식 0.3 / 공식 action_scale 0.1). 근거는 `docs/07` §5 | `configs/rl.yaml`, `rl/learner.py` | 없음 |
| K12 변환기 H-01 MB-07 | 공식 변환기는 그대로. `data/unify_task`가 사본에서 지시문만 하나로 바꾼다(`docs/05` §6) | `data/unify_task.py` | `test_offline_tools.UnifyTask` |
| R-04 | `ls-files -z` | `executor/robot_run.py`, `tools/deploy_stamp.py` | 없음 |
| R-06 | terminate 뒤에도 살아 있으면 kill | `safety/watchdog.py` | `test_watchdog_order` |
