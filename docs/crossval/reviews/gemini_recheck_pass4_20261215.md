---
reviewer: gemini (gemini-4-neon-high, agy)
type: recheck
tag: pass4
date: 20261215
inputs: [docs/crossval/reviews/_prompts/recheck2_resolution.md docs/crossval/reviews/_prompts/recheck2_diff.patch]
---

## §1 결론

**불가** (현 커밋 그대로 `dry → base_only → zero` 진입 불가).  
R-01·R-04·R-06·E-08·M3-01·M3-03·F2-06·K6·K7·K15·K29·K30은 코드상 해소됐지만, (1) `run_dry`의 `_watchdog_stop`이 `try` 바깥에서 `arm(check_only=True)`을 호출하고 `ctx.operator.begin()`을 재무장 **뒤**에 실행해 `dry`의 `s` 경로에서 크래시·오탐 `SystemFault`를 낼 수 있으며(`S-04`, P1 `[정적 확인]`), (2) `safety/config.py`가 `full_task: null`을 허용하는지(`S-01`, P0 `[의심]`), `Rby1Env.disarm()`이 `close()` 실패 후 `self.watchdog = None`을 보장하는지(`S-02`, P0 `[의심]`), `reset.teleop_step_rad`의 `limits.step_rad` 상한이 강제되는지(`S-03`, P1 `[의심]`), `_send()`의 watchdog 경쟁 조건이 닫혔는지(`S-05`, P1 `[의심]`)가 diff만으로는 확인되지 않고 이번 수정 이후 **테스트가 한 번도 실행되지 않았다**. §5의 필수 항목을 확인·수정한 뒤 전체 테스트와 `./verify.sh`를 통과해야 `dry → base_only → zero`에 진입할 수 있다.

---

## §2 수정 판정 표

| ID | 판정 | 근거(file:line) | 비고 |
|---|---|---|---|
| R-01 | 해소 | `rby1_resfit/safety/watchdog.py:94-99` | 검사 순서를 실패(`<-1`) → 확정 정지(`-1, 2` 또는 `interrupt`) → 자식 무통보 종료로 바로잡음. 다만 자식이 `status==1`로 죽은 뒤 `s`가 눌리면 `require()`는 `Rejected`를 내며, `attempt`의 `_disarm`(`exitcode != 0`)과 `run_dry`의 `status == 2` 검사에서 걸러짐 |
| R-02 | 부분 해소 | `rby1_resfit/executor/robot_run.py:263-280, 300-308, 431-463` | `_halt`/`_disarm`이 예외를 삼키고 세션을 유지하며 `attempt`에서 실패를 `x`(`system_fault=True`) 또는 `stop_error`로 남김. 그러나 `Rby1Env.disarm()`의 `self.watchdog = None` 보장 여부(`S-02`), `reset()`의 `"정지했다"` 오표시·이중 `_halt`·`dog_error` 유실·`failure_code` 잔류(`S-07`)가 남음 |
| R-04 | 해소 | `rby1_resfit/executor/robot_run.py:93`, `rby1_resfit/tools/deploy_stamp.py:33` | 양쪽 모두 `git ls-files -z` + `split("\0")`로 교체 |
| R-06 | 해소 | `rby1_resfit/safety/watchdog.py:119-123` | `terminate()` 뒤 생존 시 `kill()` + `join(2)` 추가, `exitcode != 0`으로 `SystemFault` 발생 |
| E-08 | 해소 | `rby1_resfit/executor/rby1_env.py:47, 69, 207-209`, `rby1_resfit/executor/robot_run.py:943, 986, 1040` | 하드코딩 `0.5`를 `safety.rule.close`(`grip_close`)로 교체하고 `None`이면 `SystemFault`로 거부. 단, diff 밖 다른 `Rby1Env` 호출자(테스트·e2e)의 `grip_close` 전달 여부는 `[미확인]` |
| M3-01 | 해소 | `rby1_resfit/data/key_listener.py:16-29, 51-69` | CSI(`\x1b[...`)·SS3(`\x1bO.`) 시퀀스를 버리고 0.1 s 무입력 시 `pending` 초기화. `\x1bs` 등 일반 키는 통과해 `s`와 판정 키가 보존됨(의도적 `Esc`+`[`+`s` / `Esc`+`O`+`s` 100 ms 이내 연속 입력만 예외) |
| M3-03 / C2-07 | 해소 | `rby1_resfit/rl/retention.py:18-21, 36`, `rby1_resfit/tests/test_learner_exchange.py:200` | 95% Wilson 하한식 정확, 동점 시 뒤 스냅숏 유지 |
| M2-02 | 부분 해소 | `rby1_resfit/executor/robot_run.py:643-651, 921-926`, `rby1_resfit/executor/session.py:81-82` | `zero`/`train`/`eval`/`full`의 접속 전 actor 검사와 `run_attempt`의 스냅숏 `alignment_rule` 검사는 해소. `ab` 단계가 계획 폴더에서 actor 경로를 읽는 경우 접속 전 검사 누락 가능(`S-08`) |
| F2-13 | 부분 해소 | `rby1_resfit/executor/robot_run.py:118, 557-635`, `rby1_resfit/executor/rby1_env.py:139-144` | `dry`에서 `arm(check_only=True)`으로 watchdog을 켜고 `watchdog_stop`을 `healthy()`에 반영함. 그러나 `_watchdog_stop` 예외 미포착과 `operator.begin()` 순서 결함 존재(`S-04`) |
| F2-06 | 해소 | `rby1_resfit/safety/checks.py:59, 80`, `rby1_resfit/executor/episode_runner.py:29, 230`, `rby1_resfit/executor/robot_run.py:45, 52, 71` | `TORQUE_CURRENT`, `ZERO_CHECK` 상수 공유 |
| K30 / F2-04 / MB-01 | 해소 | `rby1_resfit/executor/robot_run.py:968-971`, `docs/12_decisions.md:330-331` | `robot.connect()` 직전 빈 그리퍼 확인(`y` 필수) 추가. SDK 무전원 `GetState` 유효성은 문서와 같이 `[미확인]` |
| K35 / G-03 | 부분 해소 | `rby1_resfit/executor/rby1_env.py:102, 114-119`, `rby1_resfit/robot/mock_rby1.py:30, 40` | 실로봇 관측 시각을 `min(start, _camera_time())`로 계산. 그러나 `NaN`/`inf` 미검사, mock에서 `_camera_time()` 미실행, `rby1-lerobot`의 `latest_timestamp` 실제 갱신 여부는 `[미확인]`(`S-09`) |
| K24 / G-04 | 부분 해소 | `rby1_resfit/executor/rby1_env.py:182-187` | `_send()`의 `except SystemFault`에서 `watchdog.require()`를 재호출함. 그러나 watchdog의 `cancel_control()` 응답 전에 `send_action()`이 먼저 실패하면 `status==1`이라 여전히 `SystemFault`로 빠질 경쟁 창 존재(`S-05`) |
| K6 나머지 | 해소 | `rby1_resfit/executor/episode_runner.py:168, 251, 264` | `sent_at` 기준 직전 송신 이후 실제 경과 시간을 `max(pause, time.monotonic() - sent_at)`으로 반영 |
| K7 나머지 | 해소 | `rby1_resfit/executor/rby1_env.py:94` | 관측 재시도 루프마다 `self.beat()` 호출 |
| K15 / R-07 / M2-01 | 해소 | `rby1_resfit/executor/episode_runner.py:191, 207, 312-315` | `full_task`에서는 정렬 이탈·chunk 재설정 시 조기 종료하지 않고 `notes["gate_failure"]`만 기록; 정렬 구간에서는 `F8`/`success`를 덮지 않음 |
| K27 / B-09, K46 / I-05 | 부분 해소 | `rby1_resfit/safety/config.py:66-77, 244-253`, `rby1_resfit/configs/safety.yaml:61-66`, `rby1_resfit/tools/pilot_report.py:299-317, 483`, `rby1_resfit/executor/robot_run.py:401-403, 918-920` | `full_task` 박스·`max_steps` 계산 및 `null` 시 실기 `full` 거부 구현. 그러나 `load_safety`가 `full_task: null`에서 `Incomplete`를 낼 위험(`S-01`)과 `pilot_report` `p95`에 정렬 전용 시연이 섞이는 점(`S-11`)이 남음 |
| K29 / F2-03 | 해소 | `rby1_resfit/safety/config.py:20, 60-62`, `rby1_resfit/executor/robot_run.py:915-917` | 실로봇에서 `dry_seconds < 30`, `base_only_attempts < 10`, `zero_attempts < 10` 거부 |
| ADR-043 (`teleop_step_rad`) | 부분 해소 | `rby1_resfit/safety/config.py:49-51, 230-233, 292`, `rby1_resfit/executor/rby1_env.py:271-283, 321`, `rby1_resfit/executor/robot_run.py:299` | `reset.teleop_step_rad` 분리는 완료했으나, 문서가 명시한 `limits.step_rad` 상한 강제가 `config.py`·`rby1_env.py`에 없음(`S-03`) |
| `noise_clip` | 부분 해소 | `rby1_resfit/configs/rl.yaml:15`, `rby1_resfit/rl/learner.py:38`, `docs/07_resfit_rl_design.md:111` | `±1` 클램프 아래 `>=2.0`이 무효라는 계산은 맞고 실무 영향은 극미하나, 공식 코드 적용 공간 미확인 및 `σ` 환산 비대칭(`S-10`) |
| K12 / H-01 / MB-07 (`unify_task`) | 부분 해소 | `rby1_resfit/data/unify_task.py:1-105`, `docs/05_data_collection.md:151-156` | `unify` 자체는 `unlink()` 후 써서 원본을 바꾸지 않고 `rec["tasks"] != [task]` 거부로 QA 제외 우회도 막음. 그러나 `_resfit_meta` 하드링크로 사후 편집 시 원본 오염 위험이 있고, 사본 QA/변환 시 ADR-042/044 `recorded_tasks`·제외 사유 감사 추적이 소실됨(`S-06`) |
| A-01 되돌림 (`4181a72`) | 부분 해소 | `rby1_resfit/robot/recording_rby1.py:56-75`, `rby1_resfit/robot/hold_rby1.py:31-33, 88-95`, `docs/12_decisions.md:338` | 사용자 결정(ADR-047)대로 녹화 경로를 X와 맞추고 `HoldRby1`에 읽기 전용 검사를 이동. 다만 `recording_rby1.CUTOFF`·`configure()` 제거로 기존 단위 테스트가 깨질 수 있음(`S-08`) |

---

## §3 새 지적 표

| ID | 심각도 | 위치 | 문제 | 근거 | 확인 수준 | 제안 |
|---|---|---|---|---|---|---|
| S-01 | P0 | `rby1_resfit/safety/config.py:19, 244-253`, `rby1_resfit/configs/safety.yaml:61-66` | `configs/safety.yaml`에 `null` 값으로 `full_task` 섹션을 추가했으나 `UNAPPROVED` 및 `load_safety` 상단 누락 검사는 수정되지 않음. `load_safety`가 `raw` 전체에서 `UNAPPROVED`만 빼고 `_missing()`을 돌린다면 `full_task`가 비어 있는 상태에서 `dry`/`base_only`/`zero`/`train`까지 모두 `Incomplete`로 중단됨 | `safety/config.py:19`에 `UNAPPROVED = ("approved_by", "approved_date")`가 유지되고 상단부 diff 없음; `safety.yaml:61-66`은 전부 `null` (`load_safety` 150~202줄은 diff 미포함) | `[의심]` | `load_safety` 전체 누락 검사에서 `full_task`를 제외하고, `full_task` 내부 키 일부 누락·부분 `null` 정책을 명시 검증. 아울러 `full_task`를 추후 채울 때 `safety.digest` 변경이 `StageLog`를 무효화하는지도 확인 |
| S-02 | P0 | `rby1_resfit/executor/robot_run.py:273-280, 431, 564-565`, `rby1_resfit/executor/rby1_env.py:139-142` | `_disarm()`이 `ctx.env.disarm()`의 `SystemFault`를 삼키고 세션을 유지함. `Rby1Env.disarm()`이 `watchdog.close()` 예외 발생 시 `finally`로 `self.watchdog = None`을 초기화하지 않으면 죽은 watchdog이 남아 다음 `arm()`이 조기 반환(`self.watchdog is not None`)해 새 watchdog을 기동하지 못함 | `watchdog.py:122-123`은 `kill()`/`status<-1` 시 `SystemFault` 발생; `rby1_env.py:141`은 `self.watchdog is not None`이면 `return` (`disarm()` 본문은 diff 미포함) | `[의심]` | `Rby1Env.disarm()`에서 `try: dog.close() finally: self.watchdog = None` 보장 및 실패 후 `arm()` 재기동 테스트 추가 |
| S-03 | P1 | `rby1_resfit/safety/config.py:227-234`, `rby1_resfit/executor/rby1_env.py:277, 321`, `rby1_resfit/configs/safety.yaml:55-57` | 문서(`safety.yaml:56`, `docs/08:177`, `docs/12:335`)는 `reset.teleop_step_rad`가 `limits.step_rad`로 상한 제한된다고 명시하지만, `config.py:232`는 양수만 검사하고 `rby1_env.py:277, 321`도 `step`을 그대로 `check_reset`에 전달함. `check_reset`/`_joints`가 `np.minimum(step, limits.step)`을 하지 않으면 `limits.step_rad` 초과 설정이 통과함 | `safety/config.py:232-233`, `rby1_env.py:277, 321` (`safety/checks.py`의 `check_reset`/`_joints` 스텝 비교 줄은 diff 미포함) | `[의심]` | `safety/config.py`에서 `teleop_step > limits.step` 거부 또는 `np.minimum(motion.teleop_step, limits.step)` 클램프 적용 및 단위 테스트 추가 |
| S-04 | P1 | `rby1_resfit/executor/robot_run.py:557-566, 589-605, 115` | `run_dry`의 `s` 처리에 3가지 결함: (1) `589-594`가 `try:`(`595`) 바깥이라 `_watchdog_stop` 안의 `arm(check_only=True)`(`565`) 실패 시 `dry` 결과 기록 없이 크래시; (2) `ctx.operator.begin()`(`594`)이 새 watchdog `arm()`(`565`) **뒤**에 있어, 재무장 중 `s` 재입력/키반복 시 새 watchdog `interrupt`는 켜지고 `operator.stopped`는 지워져 `603`에서 `"watchdog stop without s"` `SystemFault`로 오탐 실패; (3) `589`~`598` 사이 `s` 입력 시 `598`이 `Rejected`를 내 `ages.append`(`612`)를 건너뛰어 `frames == round(dry_seconds*30)-1`로 `healthy()`(`115`) 실패 | `robot_run.py:564-565, 589-605, 612, 115` | `[정적 확인]` | `ctx.operator.begin()`을 `_disarm(ctx)` 직후·`arm(check_only=True)` 직전으로 이동하고, `_watchdog_stop`을 `try:` 내부(또는 예외 포착 후 `events` 기록 + `False` 반환)로 감싸며, `s`로 `Rejected`가 난 프레임은 `frames` 카운트에서 손실되지 않게 처리 |
| S-05 | P1 | `rby1_resfit/executor/rby1_env.py:182-187`, `rby1_resfit/safety/watchdog.py:94-100` | `_send()`의 `except SystemFault:`가 `watchdog.require()`를 즉시 1회 호출함. 한계 정지(`status=-1`)는 `interrupt`가 `False`이고 자식이 `cancel_control()` 응답을 받은 뒤 `status.value`를 갱신하므로(`watchdog.py:95`), 로봇이 스트림을 먼저 끊어 `send_action()`이 `cancel_control()` 응답보다 먼저 실패하면 `status.value == 1`로 통과해 실제 한계 정지가 F8 대신 무효(`x`)로 버려짐 | `rby1_env.py:184-187`, `watchdog.py:95-97` (`watchdog.py:43-53` 모니터 루프는 diff 미포함) | `[의심]` | watchdog이 `cancel_control()` 직전에 정지 진입 플래그를 세우거나, `_send()` `except SystemFault:`에서 짧은 폴링(예: 50~100 ms) 후 `watchdog.require()` 재확인 |
| S-06 | P1 | `rby1_resfit/data/unify_task.py:73-74, 79, 88`, `docs/05_data_collection.md:149, 151-156` | (1) `unify_task`가 `meta_copy`의 비수정 별도 JSON을 하드링크(`_link`)로 생성해, 사본 `_resfit_meta`에 `edit_stage_meta` 등을 인플레이스로 쓰면 **원본 `_resfit_meta`가 변경**됨. (2) `task_order=="final"` 옛 에피소드의 별도 JSON `task`를 `final`로 덮어쓰고 구값을 `original_task`에 두므로, 사본으로 `qa_episodes`·변환기를 실행하면 `meta/resfit_selection.json`의 `recorded_tasks`와 에피소드별 지시문 처리 기록(ADR-042/044, `docs/05:149`)이 소실되고 제외 에피소드 사유도 `v3/sidecar mismatch`로 바뀜 | `unify_task.py:74, 79, 88`, `docs/05_data_collection.md:149, 154, 156` (`qa_episodes.py`는 diff 미포함이라 `original_task` 미사용 여부는 문서 대조 기준) | `[정적 확인]` | `meta_copy`는 항상 `shutil.copy2`로 실복사하고, `qa_episodes`가 `original_task`를 `recorded_task`로 보존하도록 연동하거나 `resfit_selection.json` 기록 정책을 문서·코드에서 일치시킴 |
| S-07 | P2 | `rby1_resfit/executor/robot_run.py:300-306, 431-463` | (1) `reset()`이 `_halt(ctx)` 반환값을 무시하고 실패 시에도 `"정지했다. t로 다시 시도한다"`라고 출력해 운영자를 오도; (2) `attempt()` `432`의 `halted = stop_error or dog_error`가 둘 다 실패 시 `dog_error`를 누락; (3) `run_attempt` 예외 시 내부 `finally`와 외부 `except`에서 `_halt(ctx)`가 중복 호출되고, `ctx.env.arm()` 예외 시 `except`의 `_halt` 실패 반환값이 `record["stop_error"]`에 기록되지 않음; (4) `SafetyStop` 뒤 `halted`로 `result="x"` 덮어쓰기 시 `failure_code="F8"`, `f8_reason`이 레코드에 잔류 | `robot_run.py:301-305, 431-463` | `[정적 확인]` | `reset()`은 `_halt` 실패 시 `"정지 명령 실패, 1 s 후 정지 직접 확인"`으로 문구 분기; `attempt()`는 두 오류를 결합하고 중복 `_halt` 제거, `arm()` 예외 `_halt` 결과도 `halted`에 반영, `result="x"` 전환 시 `failure_code`/`f8_reason` 삭제 |
| S-08 | P2 | `rby1_resfit/robot/recording_rby1.py:56-75`, `rby1_resfit/robot/hold_rby1.py:31-33`, `rby1_resfit/executor/robot_run.py:921-926` | (1) `recording_rby1.py`에서 `CUTOFF`와 `configure()`를 제거해 기존 단위 테스트 중 `recording_rby1.CUTOFF` import 또는 `RecordingRby1.configure()` 읽기 전용 검증 테스트가 실패할 수 있음(또한 ADR-047에 따라 DB 쓰기 금지가 `HoldRby1` 범위로 좁혀진 점을 `docs/08`에도 명시 필요). (2) `robot_run.py:922-926`의 접속 전 actor 검사가 `zero`/`train`/`args.checkpoint`만 검사해 `ab` 단계가 계획 폴더에서 actor를 읽는다면 `robot.connect()` 전에 검사하지 못함 | `recording_rby1.py:56-75`, `hold_rby1.py:31-33`, `robot_run.py:921-926` (기존 테스트 및 `run_ab`/CLI 파서는 diff 미포함) | `[의심]` | 전체 단위 테스트 실행으로 `RecordingRby1` 관련 테스트 정합성 확인 및 `ab` 단계의 계획 폴더 actor 경로를 `build()`의 `robot.connect()` 전 검사에 포함 |
| S-09 | P2 | `rby1_resfit/executor/rby1_env.py:102, 114-119` | `_camera_time()`이 `isinstance(t, float)`만 검사해 `NaN`/`+inf`가 들어오면 Python `min(start, nan) == start`로 카메라 지연이 0으로 숨겨짐. 또한 mock 경로(`102`)가 `_camera_time()`을 건너뛰어 E2E에서 미검증이며, `rby1-lerobot`이 `async_read()`로 `latest_timestamp`를 실제 갱신하는지도 `[미확인]`(동기 `read()`면 실기 `dry` 첫 프레임에서 즉시 `SystemFault`) | `rby1_env.py:102, 117-119` (`camera_realsense.py`·`rby1.py`는 diff 미포함) | `[정적 확인]` (`NaN`/`inf`), `[미확인]` (실기 갱신) | `not isinstance(t, float) or not math.isfinite(t)` 검사 추가 및 `rby1-lerobot`의 `get_observation()`이 `async_read()`를 쓰는지 확인 |
| S-10 | P2 | `docs/07_resfit_rl_design.md:111`, `rby1_resfit/configs/rl.yaml:15`, `rby1_resfit/rl/learner.py:38` | `noise_clip = 3.0` 환산(`0.3 / 0.1 = 3.0`)이 맞다면 공식 `σ = 0.05`도 정규화 공간 절대값이므로 우리 단위로는 `0.05 / 0.1 = 0.5`가 되어야 하는데 `target_noise`는 `0.25`로 유지돼 비대칭. 반대로 공식이 무스케일 `[-1, 1]` 공간에서 `0.05`/`0.3`을 적용한다면 10배 환산 오류임(단, 우리 코드가 `±1` 클램프하고 `σ=0.25`라 `1.5`든 `3.0`이든 실질 차이는 ~`1e-9` 수준) | `docs/07_resfit_rl_design.md:111` (공식 `rlpd.py:102`, `residual_td3.py:67-68,97`, `actor.py:170-172`와 `learner.py:353` 미첨부) | `[의심]` | 공식 `rlpd.py`/`actor.py`에서 `stddev`·`stddev_clip`의 적용 공간을 대조해 `docs/07` §5의 `σ`·`clip` 단위를 일관되게 정리 |
| S-11 | P3 | `rby1_resfit/data/unify_task.py:37`, `rby1_resfit/tools/pilot_report.py:483` | (1) `_replace_column`에서 `get_field_index(name)`이 `-1`을 반환할 때 검사 없이 `schema.field(-1)`로 마지막 컬럼을 참조; (2) `pilot_report.py:483`의 `full_task` `p95` 길이 계산에 전체 작업 시연(80)과 정렬 전용 시연(20)이 함께 들어가 `max_steps`가 소폭 과소추정될 수 있음 | `unify_task.py:37-39`, `pilot_report.py:315, 483` | `[정적 확인]` | `if i < 0: raise KeyError(name)` 추가; `full_task`는 전체 작업 시연만 분리하거나 `p95` 혼입 한계를 출력에 명시 |

---

## §4 테스트 정적 판정

| 테스트 | 통과 예상 / 실패 예상 / [미확인] | 이유 |
|---|---|---|
| `test_watchdog_order.py::WatchdogOrder::test_confirmed_stop_after_monitor_exit_is_rejected_not_fault` | 통과 예상 | `watchdog.py:94-97` 순서(`status<-1` → `status in (-1,2)`)와 정확히 일치 (`Watchdog.__init__` 시그니처는 diff 밖이라 전제) |
| `test_watchdog_order.py::WatchdogOrder::test_failed_stop_or_silent_exit_is_a_fault` | 통과 예상 | `status in (-2, -3)`은 `94`, `status == 1, alive=False`는 `98`에서 `SystemFault` 발생 |
| `test_watchdog_order.py::WatchdogOrder::test_interrupt_is_rejected_even_with_a_dead_child` | 통과 예상 | `watchdog.py:96`이 `interrupt.is_set()`을 `98`보다 먼저 검사해 `Rejected` 발생 |
| `test_watchdog_order.py::WatchdogOrder::test_close_kills_a_monitor_that_ignores_terminate` | 통과 예상 | `watchdog.py:119-123`이 `kill()` 후 `exitcode=-9 != 0`으로 `SystemFault` 발생 |
| `test_operator_paths.py::HaltDisarm::test_failures_are_reported_not_raised` | 통과 예상 | `_halt`→`"stop failed: ..."`, `_disarm`→`"watchdog: ..."`, `ctx.say` 2회 호출 일치 |
| `test_operator_paths.py::HaltDisarm::test_success_returns_none` | 통과 예상 | 예외 없을 때 둘 다 `None` 반환 |
| `test_operator_paths.py::DryVerdict::test_unconfirmed_watchdog_stop_fails_dry` | [미확인] | `healthy()` 로직(`robot_run.py:118`) 자체는 통과 예상이나, `write_safety()`가 `mock_values()`(`teleop_step_rad` 포함)를 쓰는지 여부가 diff 밖(`test_safety_config.py` 미첨부) |
| `test_operator_paths.py::SharedReasons::test_blocking_reasons_are_the_raised_constants` | 통과 예상 | `DRY_BLOCKING`, `ZERO_CHECK` 동일 객체 및 `Rejected(TORQUE_CURRENT)`, `Rejected)(ZERO_CHECK)` 문자열이 소스에 정확히 존재 |
| `test_operator_paths.py::PreConnectOrder::test_actor_check_and_empty_gripper_question_come_before_connect` | 통과 예상 | `robot_run.build` 소스에서 `below_floor()`(`915`), `_check_actor(path`(`926`), `양손 그리퍼가 비어 있는가`(`969`) 모두 `robot.connect()`(`971`) 앞 |
| `test_env_inputs.py::GripThreshold::test_threshold_is_gate_close` | 통과 예상 | `rby1_env.py:209` `< self.grip_close` 분기 정확히 일치 |
| `test_env_inputs.py::GripThreshold::test_missing_threshold_refuses` | 통과 예상 | `rby1_env.py:207-208` `grip_close is None` → `SystemFault` 일치 |
| `test_env_inputs.py::CameraTime::test_oldest_frame_in_executor_clock` | 통과 예상 | `rby1_env.py:119` `100.0 - (perf_counter() - (now - 0.05))` ≈ `99.95` (오차 0.02 이내) |
| `test_env_inputs.py::CameraTime::test_missing_stamp_refuses` | 통과 예상 | `None` 또는 카메라 2대 모두 `rby1_env.py:117-118`에서 `SystemFault` 발생 |
| `test_env_inputs.py::SendRace::test_send_failed_by_a_watchdog_stop_is_f8` | 통과 예상 | `_send()`의 사전 `require()`(1회) 통과 → `send_action()` `SystemFault` → `except`의 `require()`(2회) `Rejected` 발생 (`_send()` 168~178줄이 다른 속성을 참조하지 않는다는 전제) |
| `test_env_inputs.py::SendRace::test_send_failure_without_a_stop_stays_a_fault` | 통과 예상 | 2회차 `require()`가 정상 반환해 `rby1_env.py:187` `raise`로 `SystemFault` 재발생 |
| `test_env_inputs.py::EscapeSequences::test_function_and_arrow_keys_send_nothing` | 통과 예상 | CSI/SS3/중첩 ESC 6개 시퀀스 모두 `[]` 반환 확인 |
| `test_env_inputs.py::EscapeSequences::test_plain_keys_and_alt_keys_pass` | 통과 예상 | `"1\x1b[15~0s"`→`["1","0","s"]`, `"\x1bs"`→`["s"]` 확인 |
| `test_offline_tools.py::WilsonRanking::test_one_lucky_episode_does_not_beat_a_long_record` | 통과 예상 | `wilson_lower(1,1)≈0.207 < wilson_lower(18,20)≈0.699`, `wilson_lower(0,5)≈0.0`, `best_evaluated`→`10` |
| `test_offline_tools.py::FullTaskBox::test_box_covers_whole_episodes_and_steps_use_p95` | 통과 예상 | `left_min/max`, `right_max`, `ceil(1.2*p95)=111`, `configs/safety.yaml` `full_task` 키 집합 일치 (`Recorded` 인자 순서는 `[미확인]`) |
| `test_offline_tools.py::UnifyTask::test_copy_has_one_prompt_and_the_source_is_untouched` | [미확인] | `unify()` 로직과 검증 식은 모두 일치하나 `qa_episodes._load_v3`가 `setUp`의 최소 스키마(`videos/`·`stats.json` 없음)를 받고 `rec["tasks"]`를 `list`로 돌려주는지가 diff 밖 |
| `test_offline_tools.py::UnifyTask::test_prompt_mismatch_and_existing_output_are_refused` | [미확인] | 위와 동일(`_load_v3` 전제 통과 시 `ValueError("prompts differ")`와 `FileExistsError` 통과 예상) |
| `test_offline_tools.py::SafetySections::test_stage_floors` | 통과 예상 | `below_floor()` 반환 길이 0과 2 일치 |
| `test_offline_tools.py::SafetySections::test_full_task_needs_every_value` | **[미확인] (실패 의심)** | **`S-01`과 직결**: `load_safety` 상단이 `raw` 전체에서 `UNAPPROVED`만 빼고 `_missing()`을 돌린다면 152줄(`full_task={**whole, "max_steps": None}`)이 `None` 반환 대신 `Incomplete`를 내며 **실패**함. 섹션별 검사라면 통과 |
| `test_offline_tools.py::SafetySections::test_teleop_step_is_its_own_positive_value` | [미확인] | `config.py:230-233` 로직 자체는 통과 예상(`write_safety`의 점표기 키 지원 및 `mock_values()` 사용 전제) |

---

## §5 진입 전 필수 항목

- **전체 테스트 + `./verify.sh` 실제 실행** (이번 수정 테스트 4개 파일 + 기존 `RecordingRby1`·`test_safety_config`·`test_robot_env` 포함)
- **`S-01`** (P0 `[의심]`): `configs/safety.yaml`(`full_task: null`) 상태에서 `load_safety()` 통과 확인/수정
- **`S-02`** (P0 `[의심]`): `Rby1Env.disarm()`이 `watchdog.close()` 예외 시 `self.watchdog = None`을 보장하는지 확인/수정
- **`S-03`** (P1 `[의심]`): `reset.teleop_step_rad`의 `limits.step_rad` 상한 강제 확인/수정 (`base_only`/`zero` 리셋 텔레옵 경로)
- **`S-04`** (P1 `[정적 확인]`): `run_dry`의 `_watchdog_stop` 예외 포착 및 `ctx.operator.begin()` 순서 수정 (`dry` 진입 직결)
- **`S-05`** (P1 `[의심]`): `Rby1Env._send()`와 watchdog `cancel_control()` 응답 간 `status==1` 경쟁 조건 확인/보강
- **`S-07` 중 `reset()` 문구** (P2 `[정적 확인]`): `_halt` 실패 시 `"정지했다"` 오표시 수정
- **`S-09` 중 실기 `latest_timestamp`** (`[미확인]`): `rby1-lerobot` `get_observation()`이 `RealSenseCamera.async_read()`로 `latest_timestamp`를 실제 갱신하는지 확인 (`dry` 첫 프레임 중단 방지)

*(참고: `S-06`은 데이터 변환/시연 QA 전까지, `S-08`의 `ab` 접속 전 검사는 `ab` 진입 전까지, `S-10`은 `train` 진입 전까지 해소 필요)*

---

## §6 `[의심]` 항목 재현 테스트 코드

```python
"""Cross-validation reproduction tests for S-01, S-02, S-03, S-05, S-08."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import numpy as np

from rby1_resfit.executor.rby1_env import Rby1Env
from rby1_resfit.safety.checks import Rejected, SystemFault, check_reset
from rby1_resfit.safety.config import load_safety
from rby1_resfit.tests.test_safety_config import write_safety


class TestS01FullTaskNullLoad(unittest.TestCase):
    """S-01: full_task가 null일 때 load_safety가 Incomplete로 깨지면 결함."""

    def test_null_full_task_does_not_block_other_stages(self):
        with TemporaryDirectory() as d:
            null_full = {
                "left_min_m": None,
                "left_max_m": None,
                "right_min_m": None,
                "right_max_m": None,
                "max_steps": None,
            }
            safety = load_safety(write_safety(Path(d), full_task=null_full))
            self.assertIsNone(safety.full_task)


class TestS02DisarmClearsWatchdogOnCloseFailure(unittest.TestCase):
    """S-02: watchdog.close()가 SystemFault를 내도 self.watchdog가 None이 아니면 결함."""

    def test_disarm_resets_watchdog_even_when_close_raises(self):
        class _BrokenDog:
            def close(self):
                raise SystemFault("Watchdog connection, heartbeat or stop failed")

        env = object.__new__(Rby1Env)
        env.watchdog = _BrokenDog()
        with self.assertRaises(SystemFault):
            env.disarm()
        # 실패하면 다음 arm()이 self.watchdog is not None으로 조기 반환해 새 watchdog을 못 켬
        self.assertIsNone(env.watchdog)


class TestS03TeleopStepUpperBound(unittest.TestCase):
    """S-03: reset.teleop_step_rad가 limits.step_rad를 넘을 때 제한되지 않으면 결함."""

    def test_teleop_step_cannot_exceed_limits_step(self):
        with TemporaryDirectory() as d:
            big = {"right": [10.0] * 7, "left": [10.0] * 7}
            path = write_safety(Path(d), **{"reset.teleop_step_rad": big})
            try:
                safety = load_safety(path)
            except ValueError:
                return  # load_safety가 거부하면 안전
            # 로더가 허용했다면 teleop_step 자체가 limits.step 이하로 클램프되었거나 check_reset이 거부해야 함
            if np.any(safety.reset.teleop_step > safety.limits.step):
                obs = SimpleNamespace(
                    q=np.zeros(26),
                    torque=np.zeros(26),
                    gravity=np.zeros(26),
                    current=np.zeros(26),
                )
                prev = np.zeros(16)
                proposed = np.zeros(16)
                proposed[0] = float(safety.limits.step[0]) * 1.5
                model = SimpleNamespace(
                    fk=lambda q, right=False: np.eye(4),
                    target=lambda q, a: q,
                )
                with self.assertRaises(Rejected):
                    check_reset(
                        model, obs, prev, proposed, safety.limits,
                        age=0.0, step=safety.reset.teleop_step,
                    )


class TestS05SendCancelRace(unittest.TestCase):
    """S-05: send_action 실패 직후 watchdog status가 아직 1이면 한계 정지가 SystemFault로 새는지 확인."""

    def test_delayed_status_update_after_send_fault(self):
        class _SlowStatusDog:
            def __init__(self):
                self.calls = 0

            def require(self):
                self.calls += 1
                # 1회차(사전 검사): 정상, 2회차(send 실패 직후): cancel_control 응답 전이라 아직 status==1,
                # 3회차(짧은 대기 후): status==-1 반영 완료
                if self.calls >= 3:
                    raise Rejected("Operator stop or joint load limit exceeded")

        class _Robot:
            def send_action(self, action):
                raise SystemFault("stream closed by cancel_control")

        env = object.__new__(Rby1Env)
        env.__dict__.update(
            commands=True, is_mock=True, allow_real=False,
            watchdog=_SlowStatusDog(), robot=_Robot(), _moving=False,
        )
        # 실패(SystemFault 발생)하면 즉시 1회 require()만 해서 cancel 응답 지연을 놓치는 결함 재현
        with self.assertRaises(Rejected) as caught:
            env._send(np.zeros(16))
        self.assertNotIsInstance(caught.exception, SystemFault)


class TestS08RecordingRby1AndAbPreConnect(unittest.TestCase):
    """S-08: ab 단계가 robot.connect() 전에 actor를 검사하는지 확인."""

    def test_ab_checks_actor_before_connect(self):
        import inspect
        from rby1_resfit.executor import robot_run

        source = inspect.getsource(robot_run.build)
        connect = source.index("robot.connect()")
        # ab 분기가 robot.connect() 전에 actor 검증을 포함하지 않으면 실패
        self.assertIn('"ab"', source[:connect])


if __name__ == "__main__":
    unittest.main()
```

