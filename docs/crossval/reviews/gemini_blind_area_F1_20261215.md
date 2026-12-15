---
reviewer: gemini (gemini-4-neon-high, agy)
type: blind
tag: area_F1
date: 20261215
inputs: [docs/crossval/CODEMAP.md docs/crossval/reviews/_inputs/rby1_resfit/safety/checks.py docs/crossval/reviews/_inputs/rby1_resfit/safety/config.py docs/crossval/reviews/_inputs/rby1_resfit/safety/watchdog.py docs/crossval/reviews/_inputs/rby1_resfit/executor/rby1_env.py docs/crossval/reviews/_inputs/rby1_resfit/robot/hold_rby1.py docs/crossval/reviews/_inputs/rby1_resfit/executor/episode_runner.py docs/crossval/reviews/_inputs/rby1_resfit/configs/safety.yaml docs/crossval/reviews/_inputs/rby1_resfit/configs/robot.yaml docs/crossval/reviews/_prompts/ref/lerobot_rby1_plugin.txt docs/crossval/reviews/_prompts/ref/lerobot_rby1_command_builders.txt docs/crossval/reviews/_prompts/ref/rby1_sdk_stop_and_hold.txt]
---

## 1. 요약

- **심각도별 개수**: P0 3건, P1 5건, P2 5건, P3 0건 (총 13건; `[정적 확인]` 11건, `[의심]` 2건)
- **실로봇 RL 진입 가능 여부**: **불가** — `Rby1Env`가 `allow_real=False` 차단을 우회할 수 있고(`F1-01`), 명령 송신 후 watchdog 과부하/정지 시 `t=0` F8 유실 및 유발 잔차 행동 누락이 발생하며(`F1-02`), 리셋·텔레옵 루프에 `finally: self.stop()`이 없어 예외 시 마지막 목표를 계속 추종한다(`F1-03`).

---

## 2. 지적 표

| ID | 심각도 | 영역 | 위치(file:line) | 문제 | 근거 | 확인 수준 | 제안 수정 |
|---|---|---|---|---|---|---|---|
| F1-01 | P0 | F | `rby1_resfit/executor/rby1_env.py:58-59`, `rby1_resfit/executor/rby1_env.py:121-128`, `rby1_resfit/executor/rby1_env.py:145-158`, `rby1_resfit/executor/rby1_env.py:184-282` | `Rby1Env`의 명령 송신·리셋·텔레옵·watchdog 무장 경로가 `allow_real=False`를 검사하지 않아 실로봇 명령 차단 우회 가능 | `configs/robot.yaml:24-26`은 `executor.allow_real: false`를 실로봇 명령 차단 잠금으로 정의한다. `Rby1Env.__init__`은 `self.allow_real = allow_real and commands and not mock`으로 계산하면서도 `self.commands = commands`를 그대로 둔다. `_send()`(:146)·`arm()`(:123)·`move_joints()`(:186)·`retreat()`(:215)는 `self.commands`만 확인하고(`teleop_until_start()`는 진입 시 둘 다 미확인), `self.allow_real`을 보지 않는다. `mock=False, allow_real=False, commands=True`로 생성된 환경에서 `collect()` 외의 모든 이동 API(`step`, `move_joints`, `retreat`, `ready`, `teleop_until_start`)가 실로봇으로 명령을 보낸다. | `[정적 확인]` | `Rby1Env.__init__`에서 `self.commands = commands and (mock or allow_real)`로 강제하고, `_send()`·`arm()`·`teleop_until_start()` 진입 시에도 `not self.is_mock and not self.allow_real`이면 `Rejected`를 발생시킨다. |
| F1-02 | P0 | F, D | `rby1_resfit/executor/rby1_env.py:83-92`, `rby1_resfit/executor/rby1_env.py:103-110`, `rby1_resfit/executor/episode_runner.py:43-47`, `rby1_resfit/executor/episode_runner.py:250-260`, `rby1_resfit/executor/episode_runner.py:305-310`, `rby1_resfit/executor/episode_runner.py:326-328` | `Rby1Env.step()`이 명령 송신 **후** `observe()→beat()`에서 `Rejected`를 던져, watchdog 과부하/`s` 정지 시 `t=0` F8 유실 및 `t>0` 과부하 유발 행동(`dx_t`, `proposal_t`) 누락 | `Environment.step` 계약(`episode_runner.py:46`)은 명령 송신 후에는 `Rejected`를 던지지 않고 outcome을 반환해야 한다. 그러나 `Rby1Env.step()`(:108-110)은 `self._send(command)` 후 33 ms `pace()` 뒤 `self.observe()`를 부르고, `observe()`(:92)가 `self.beat()`→`watchdog.require()`를 호출한다. `pace()` 중 watchdog이 과부하(`status=-1`)나 `s` 키(`status=2`)를 감지하면 `step()`이 반환되지 않고 `Rejected`를 던진다. 그 결과 (1) `t=0`에서는 명령이 이미 나갔는데도 `applied`가 비어 `episode_runner.py:307-308`이 재발생시켜 F8 기록이 버려지고(§2 위반), (2) `t>0`에서는 `:256-260`이 건너뛰어져 과부하를 유발한 잔차 행동 `dx_t`·`proposal_t`가 빠지고 직전 스텝 `t-1`에 F8과 송신 전 `obs_t`가 기록되어 RL 데이터가 왜곡된다. | `[정적 확인]` | `Rby1Env.step()`에서 `self._send()` 성공 후에는 `beat()`를 건너뛰고 관측을 읽은 뒤, watchdog이 `Rejected` 상태(`status in (-1, 2)` 또는 `interrupt.is_set()`)이면 예외 대신 `(final, obs, "F8")`을 반환한다(`SystemFault`만 전파). |
| F1-03 | P0 | F | `rby1_resfit/executor/rby1_env.py:195-211`, `rby1_resfit/executor/rby1_env.py:247-282`, `rby1_resfit/safety/watchdog.py:78` | `move_joints()`와 `teleop_until_start()`에 `try...finally: self.stop()`이 없어 예외 시 마지막 목표를 계속 추종(+ `Watchdog` `daemon=True`로 `SIGTERM` 시 `cancel_control` 미실행) | `move_joints()`(:195-210)는 `SystemFault`·`Rejected`만 잡아 `self.stop()`을 호출하고 `ValueError`(예: NaN)·SDK/카메라 예외·`KeyboardInterrupt`에서는 `self.stop()`을 호출하지 않는다. `teleop_until_start()`(:247-282)는 `check_reset()` 한 줄만 `try/except`로 감싸 `observe()`(:260)·`teleop.get_action()`(:263)·`_send()`(:281)·`pace()`(:282) 예외 시 `self.stop()`을 호출하지 않는다. 또한 `Watchdog` 자식이 `daemon=True`(:78)이고 `SIGTERM` 핸들러가 없어, 미처리 예외로 부모가 종료되면 Python이 자식을 `SIGTERM`으로 즉시 종료해 `watchdog.py:48-53`의 `finally: cancel_control()`도 실행되지 못한 채 로봇이 `hold_time`(1 s) 동안 마지막 목표를 추종할 수 있다. | `[정적 확인]` | `move_joints()`와 `teleop_until_start()`의 송신 루프 전체를 `try: ... finally: self.stop()`으로 감싼다. `Watchdog._monitor`는 `SIGTERM` 수신 시 예외로 변환해 `finally: cancel_control()`이 실행되도록 시그널 핸들러를 등록한다. |
| F1-04 | P1 | F | `rby1_resfit/robot/hold_rby1.py:133-141`, `rby1_resfit/executor/rby1_env.py:112-117`, `rby1_resfit/executor/episode_runner.py:311-312`, `rby1_resfit/safety/watchdog.py:92-102` | `HoldRby1.cancel()`의 `stream.cancel()` 예외 미처리·`Rby1Env.stop()`의 조기 `_moving=False`·`Watchdog.require()`의 `status=-3` 판정 순서 결함 | (1) `HoldRby1.cancel()`(:136-138)은 `stream.cancel()` 예외를 잡지 않아, watchdog이 먼저 제어를 취소해 스트림이 닫힌 상태에서 `episode_runner.py:312` `finally: env.stop()`이 호출되면 `cancel_control()`이 성공해도 `stream.cancel()` 예외가 전파되어 F8 에피소드 반환값을 덮어쓴다. (2) `Rby1Env.stop()`(:115-117)은 `self.robot.cancel()` 전에 `self._moving = False`로 만들어, 첫 `cancel()` 실패 후 상위 코드가 `stop()`을 재호출해도 no-op이 된다. (3) `Watchdog.require()`(:94-95)는 `self.interrupt.is_set()`을 `status != 1`보다 먼저 검사하므로, `s` 키 후 `cancel_control()`이 실패해 `status == -3`이 되어도 `SystemFault` 대신 `Rejected`를 던진다. | `[정적 확인]` | `HoldRby1.cancel()`에서 `stream.cancel()` 예외를 로깅·보류하고 `cancel_control()` 성공 여부를 우선 판정한다. `Rby1Env.stop()`은 `cancel()` 성공 후에만 `self._moving = False`로 바꾼다. `Watchdog.require()`는 `status <= -2`를 `interrupt.is_set()`보다 먼저 검사해 `SystemFault`를 발생시킨다. |
| F1-05 | P1 | F | `rby1_resfit/robot/hold_rby1.py:140-141`, `rby1_resfit/safety/watchdog.py:52-53`, `rby1_resfit/safety/watchdog.py:112-113`, `rby1_resfit/executor/episode_runner.py:311-312` | Watchdog과 `HoldRby1.cancel()` 이중 정지 시, 이미 취소된 제어에 대한 `cancel_control() == False`가 정상 F8 안전 정지를 `SystemFault`로 덮어쓸 위험 | Watchdog 과부하/`s` 정지 시 `_monitor`(:52)와 `episode_runner`의 `finally: env.stop()`→`HoldRby1.cancel()`(:140)이 둘 다 `cancel_control()`을 호출한다(반대로 실행기가 먼저 정지하고 watchdog이 이어 호출할 수도 있음). 첨부된 `rby1-sdk/include/rby1-sdk/robot.h:329`에는 `bool CancelControl() const` 선언만 있어 이미 idle/취소된 상태에서의 반환값이 확인되지 않는다. 두 번째 호출이 `False`를 반환하면 `hold_rby1.py:141`은 F8 반환을 `SystemFault`로 덮어쓰고, `watchdog.py:53,112-113`은 `close()`에서 `SystemFault`를 발생시킨다. | `[의심]` | SDK에서 이미 취소된 상태의 `CancelControl()` 반환값을 확인하고, `False`를 반환한다면 `get_control_manager_state()` 등으로 제어가 실제로 멈췄는지 확인해 멱등하게 처리한다. |
| F1-06 | P1 | F, E | `rby1_resfit/executor/episode_runner.py:217-227`, `rby1_resfit/executor/episode_runner.py:305-310` | `zero_required` 위반과 `"invalid residual"` 불변식 위반이 `Rejected`로 발생해 `t >= 1`에서 F8 에피소드로 삼켜짐 | `episode_runner.py:217-218`은 `zero` 단계에서 비영 잔차가 나오면 `Rejected("Nonzero proposal in zero check")`를, `:219-227`은 오른팔/그리퍼 변조·`|dx|>limit`·`clip_q` 초과 시 `Rejected("invalid residual")`를 던진다. 그러나 `:305-310`의 `except Rejected:`가 `applied`가 비어 있지 않으면(`t >= 1`) 이를 물리적 한계 정지(`outcome = "F8"`)로 변환해 정상 `Episode`를 반환한다. 따라서 `t=0` 통과 후 `t >= 1`에서 비영 잔차나 불변식 위반이 발생해도 `zero` 단계 검증이 중단되지 않거나 손상된 정책 에피소드가 F8로 기록된다. 또한 `dx`나 `proposal[7:14]`에 NaN이 들어오면 `:223-225` 비교가 `False`가 되어 불변식 검사를 통과한다. | `[정적 확인]` | `zero_required` 위반과 `"invalid residual"`(NaN 포함)은 물리적 안전 한계가 아니라 소프트웨어/모델 결함이므로 `SystemFault`(또는 `RuntimeError`)를 발생시켜 즉시 정지·무효(`x`) 전파한다. |
| F1-07 | P1 | F | `rby1_resfit/executor/rby1_env.py:121-128`, `rby1_resfit/safety/watchdog.py:81-90`, `rby1_resfit/safety/watchdog.py:108-113` | `Rby1Env.arm()` 실패 시 `self.watchdog` 오염 및 `Watchdog.close()` 타임아웃 시 자식 프로세스 미종료 누수 | `Rby1Env.arm()`(:127-128)은 `self.watchdog = self.make_watchdog()` 직후 `arm()`이 실패하면 `self.watchdog`을 정리하지 않아 이후 `arm()` 호출이 `:123`(`self.watchdog is not None`)에서 조기 반환한다. `Watchdog.close()`(:108-113)는 `self.child.join(2)` 후 자식이 여전히 살아 있어도(SDK 연결/조회 블로킹) `terminate()`/`kill()` 없이 `SystemFault`만 던져, 고아 자식 프로세스가 살아남아 나중에 언블록될 때 만료된 heartbeat로 **다음 시도 중 `cancel_control()`을 호출**할 수 있다. | `[정적 확인]` | `Rby1Env.arm()`은 `dog.arm()` 성공 후에만 `self.watchdog = dog`를 대입하고 실패 시 `dog.close()`를 호출한다. `Watchdog.close()`는 `join(2)` 후에도 살아 있으면 `terminate()`/`kill()`로 강제 회수한다. |
| F1-08 | P1 | F | `rby1_resfit/safety/checks.py:100-111`, `rby1_resfit/configs/safety.yaml:8`, `rby1_resfit/configs/safety.yaml:21-22`, `rby1_resfit/configs/safety.yaml:28`, `rby1_resfit/executor/episode_runner.py:135-144`, `rby1_resfit/executor/episode_runner.py:153-158` | 왼팔 작업공간(`left_min`/`left_max`)과 전역 `over_insertion` 검사가 `full_task`와 정렬 구간을 구분하지 않아 `full` 단계 실행 불가 또는 RL 안전 박스 무력화 | `safety/checks.py:104-111`은 `full_task=True`를 포함한 모든 스텝(초기 `n_on` 관측 포함, `episode_runner.py:155`)에서 왼손 포트 좌표 `xyz`가 `[left_min, left_max]` 안이고 `xyz[2] <= port.depth + over_insertion`일 것을 요구한다. `configs/safety.yaml:21-22`의 좁은 정렬 박스(`±4 cm`)로 승인하면 책상 픽업부터 시작하는 `full` 단계가 step 0에서 즉시 `Rejected("workspace")`로 실패한다. 반대로 `full` 단계를 위해 박스를 책상 전체로 넓히면 `safety.yaml` 해시(:8)가 단일하므로 RL `train`의 포트 주변 안전 박스가 무력화된다. 게다가 `xyz[2] > port.depth + over_insertion`은 x·y와 무관하게 전역 적용되어 포트 옆 공간에서의 파지·전달 동작도 차단할 수 있다. | `[정적 확인]` | `safety.yaml`에 전체 작업용 왼팔 작업공간과 정렬 구간용 포트 박스를 분리 정의하고, `over_insertion` 검사는 왼손이 포트 입구 x·y 근방(정렬 박스 내)에 있을 때만 적용한다. |
| F1-09 | P2 | F | `rby1_resfit/safety/config.py:77-83`, `rby1_resfit/safety/config.py:155-159`, `rby1_resfit/safety/config.py:172-182`, `rby1_resfit/configs/safety.yaml:33` | `safety/config.py`의 승인자·날짜 placeholder/공백 통과, `gate.empty: off` YAML 1.1 boolean 파싱 함정, `rotation_axes` 범위·중복 미검증 | (1) `Safety.approved`(:79)는 `approved_date`에 `.strip()`이나 날짜 형식 검사가 없어 `"   "`, `"<YYYY-MM-DD>"`, `"TBD"`가 통과하고, `require_approval()`(:82)도 소문자 `"mock"`만 막아 `"MOCK"`, `"<APPROVER>"` 등이 통과한다. (2) `configs/safety.yaml:33`은 `"측정 전에는 off로 쓴다"`고 안내하지만 `yaml.safe_load()`(YAML 1.1)는 따옴표 없는 `empty: off`를 `False`로 파싱해 `config.py:156`의 `empty == "off"`를 타지 못하고 `ValueError`로 거부한다. (3) `config.py:178`의 `tuple(int(a) for a in axes)`는 `bool`, `{0,1,2}` 밖 값, 중복 축을 차단하지 않는다. | `[정적 확인]` | `approved_by`의 placeholder/대소문자 무관 `mock` 거부 및 `approved_date`의 `YYYY-MM-DD` 파싱 검증 추가; `gate.empty`는 `empty is False or empty == "off"` 허용(또는 문서에 `"off"` 따옴표 명시); `rotation_axes` 원소는 `type(a) is int and a in (0, 1, 2)` 및 비중복 검증 추가. |
| F1-10 | P2 | F | `rby1_resfit/executor/episode_runner.py:167-198`, `rby1_resfit/executor/episode_runner.py:236-238`, `rby1_resfit/safety/config.py:186-188` | `full_task`에서 게이트 진입 시 이중 `policy.action()` 호출의 합산 정지 시간이 `max_pause`·`hold_time`을 초과해도 미감지 | `safety/config.py:186-188`은 `max_pause <= hold_time - 0.3`(최대 0.7 s)으로 chunk 정지가 1.0 s hold 만료 전에 끝나게 의도했다. 그러나 `episode_runner.py:167` 첫 추론 후 `age >= max_age`로 `env.observe()`(:176, watchdog heartbeat 갱신)를 부르고 `gate.active and not was_active`가 되면 `:187`에서 두 번째 `policy.action()`을 호출한다. 각 호출이 0.55 s씩 걸리면 합산 1.1 s+(> 1.0 s hold) 정지하는데도, heartbeat가 중간에 갱신되고 `check()`(:237)는 두 번째 호출의 `policy.latency`(0.55 s)만 검사해 통과시킨다. | `[정적 확인]` | 두 번째 `policy.action()` 호출 시 직전 명령 이후 누적 정지 시간(`latency_1 + latency_2` 또는 `now - last_send_ts`)을 `max_pause`와 대조해 초과 시 `SystemFault`를 발생시킨다. |
| F1-11 | P2 | F | `rby1_resfit/executor/rby1_env.py:33`, `rby1_resfit/executor/rby1_env.py:83-101`, `rby1_resfit/executor/episode_runner.py:24-25` | `Rby1Env.observe()`가 실제 카메라 프레임 시각을 검사하지 않고 `start - 1/30`으로 고정해 동결된(stale) 카메라 프레임 미감지 | `Observation.timestamp` 주석(`episode_runner.py:24-25`)은 카메라를 포함한 가장 오래된 입력의 시각을 요구한다. 그러나 `Rby1Env.observe()`(:84,100)는 `cam.async_read()` 결과의 프레임 시각/번호 갱신을 확인하지 않고 항상 `start - 1/30`을 반환해, 카메라가 멈춰 오래된 프레임이 반복 반환돼도 `safety/checks.py:97`의 `max_age` 검사가 이를 잡지 못한다. | `[정적 확인]` | 카메라 래퍼에서 프레임 캡처 시각(또는 시퀀스 증가)을 노출해 `min(robot_ts, *cam_ts)`를 `Observation.timestamp`로 사용하고, 프레임 정체 시 `SystemFault`를 발생시킨다. |
| F1-12 | P2 | F | `rby1_resfit/robot/hold_rby1.py:80-147`, `rby1_resfit/executor/rby1_env.py:235-241` | `HoldRby1`이 부모 `Rby1`의 `reset()`/`move_to_ready_pose()`를 차단하지 않음 + `teleop_until_start()` 리셋 대기 중 `s`/타임아웃 미처리 및 `restart_ramp()` 누수 | (1) `HoldRby1`은 `move_to_ready_on_connect=False`만 검사할 뿐 `Rby1.reset()`(`lerobot_rby1_plugin.txt:444`)·`move_to_ready_pose()`를 오버라이드해 막지 않아, 호출 시 `safety/checks.py`와 1 s hold를 우회할 수 있다. (2) `teleop_until_start()`(:236-240)의 `while not teleop.is_reset_complete():` 루프는 `operator.stopped`와 `timeout`을 확인하지 않아 리더 리셋 행 시 무한 대기하며, 실로봇에서 `s` 입력 시 `"stop"` 반환 대신 `beat()`의 `Rejected`가 그대로 전파된다. (3) `:241`의 `restart_ramp()` 직후 명령 송신 없이 `r`이 눌리거나 첫 연결 직후 첫 시도에서는 `HoldRby1._send_joint_action()`(:127-131)의 `startup_min_time` 램프가 정책 실행 초반에 적용되어 거동이 느려지거나 `tracking` 오차를 유발할 수 있다. | `[정적 확인]` | `HoldRby1`에서 `reset()`·`move_to_ready_pose()`를 `NotImplementedError`로 차단하고, `teleop_until_start()` 리셋 대기 루프에 `operator.stopped`·`timeout` 처리를 추가한다. 텔레옵 종료 시 정책 실행용 `normal_min_time` 전환 여부를 명확히 분리한다. |
| F1-13 | P2 | F | `rby1_resfit/executor/episode_runner.py:105-112` | `episode_runner.py:108`의 `policy.infer.timeout_ms` 검사가 `<= 0`(PyZMQ 무한 대기 `-1`)을 차단하지 않음 | `episode_runner.py:108`은 `policy.infer.timeout_ms * 2 / 1000 >= limits.max_pause`로 상한만 검사해 `timeout_ms <= 0`을 통과시킨다. PyZMQ에서 `-1`은 무한 대기이므로 `Pi05.__init__`에서 양수 검증이 누락되어 있다면 bounded timeout 안전 게이트가 무력화된다(`executor/pi05_client.py` 미첨부로 `[의심]`). | `[의심]` | `episode_runner.py:108`에 `policy.infer.timeout_ms <= 0 or ...` 조건을 추가한다. |

---

## 3. Pass 2 결과

해당 없음

---

## 4. 사양 재검토

해당 없음

---

## 5. 커버리지 표

| 체크리스트 항목 | 확인함/못함 | 방법(정적 읽기, 첨부 범위) |
|---|---|---|
| 로봇으로 가는 모든 명령이 안전 모듈을 통과하는가 (우회 경로 포함) | 부분 확인 (결함 발견: `F1-01`, `F1-12`) | 첨부된 `rby1_env.py`, `episode_runner.py`, `hold_rby1.py`, `checks.py`, `lerobot_rby1_plugin.txt` 정적 읽기. 미첨부 파일(`robot_run.py`, `session.py`, `recording_rby1.py`, `record_with_stages.py` 등) 전수 grep은 불가. |
| `safety.yaml` 누락·placeholder 시 거부, 토크·전류·작업공간·over_insertion·속도 한계 | 확인함 (결함 발견: `F1-08`, `F1-09`) | `safety/config.py`, `safety/checks.py`, `configs/safety.yaml` 정적 읽기. |
| 정지 경로에서 `disconnect()` 미사용 | 부분 확인 (첨부 범위 문제 없음) | `rby1_env.py`, `hold_rby1.py`, `watchdog.py`, `episode_runner.py` 정적 읽기. `robot_run.py`·`reader.py` 등 미첨부 파일의 종료/예외 경로는 미확인. |
| hold 1 s가 실제 명령에 적용되는가 | 부분 확인 (첨부 범위 문제 없음; 호출부 미확인) | `safety/config.py`(:30,183-185), `rby1_env.py`(:79), `hold_rby1.py`(:86,109,131)과 `lerobot_rby1_command_builders.txt`(:225-257) 대조. `robot_run.py`의 `HoldRby1` 생성 인자는 미확인. |
| 예외 발생 시 로봇이 마지막 목표를 계속 추종하는 경로가 없는가, watchdog 동작 | 확인함 (결함 발견: `F1-02`, `F1-03`, `F1-04`, `F1-05`, `F1-07`, `F1-10`, `F1-11`, `F1-13`) | `rby1_env.py`, `episode_runner.py`, `watchdog.py`, `hold_rby1.py` 정적 읽기. |
| 단계 강제(`dry → base_only → zero → train`) 우회 가능성 | 부분 확인 (`zero_required` 결함 발견: `F1-06`; `StageLog` 본체 미확인) | `safety/config.py`, `configs/safety.yaml`, `episode_runner.py` 정적 읽기. `StageLog`가 구현된 `executor/robot_run.py`는 미첨부. |
| 로봇 DB 설정(저역통과 필터 등)을 바꾸는 코드가 없는가 | 부분 확인 (`HoldRby1` 문제 없음; `RecordingRby1` 미확인) | `hold_rby1.py:88-95`와 `lerobot_rby1_plugin.txt:390,437-442` 대조. 녹화용 `robot/recording_rby1.py`는 미첨부. |

---

## 6. 확인하지 못한 것과 이유

1. **`rby1_resfit/executor/robot_run.py` (미첨부)**: 유일한 실행 진입점, `StageLog`(단계 강제 사슬 `mock → dry → base_only → zero → train/eval/ab/full` 및 인자/`stage_log.jsonl` 조작 우회 가능성), `require_approval()` 호출 시점, `HoldRby1(..., hold_time=...)` 전달, `dry` 단계가 `HoldRby1.connect()`를 쓰는지 여부(만약 쓴다면 `lerobot_rby1_plugin.txt:319-379`에 따라 읽기 전용 `dry`에서도 전원/서보/제어기 활성화 및 그리퍼 호밍이 물리적으로 실행됨), 세션 예외 시 `disconnect()` 호출 여부를 확인하지 못했다.
2. **`rby1_resfit/robot/recording_rby1.py` (미첨부)**: `HoldRby1`의 부모 클래스이자 녹화 래퍼(`record_with_stages.py`)가 사용하는 로봇 클래스다. `RecordingRby1`이 `Rby1.configure()`(`lerobot_rby1_plugin.txt:441`의 `set_parameter`)를 오버라이드해 차단하는지, `resfit_latest()`와 `resfit_take_command()`가 안전하게 동기화되는지 확인하지 못했다.
3. **`rby1_resfit/robot/reader.py` (미첨부)**: `Watchdog` 기본 연결 함수 `connect_reader`가 정말 읽기 전용(`power_on`/`enable_control_manager`/`set_parameter`/`disconnect` 미호출)인지와 `cancel_control()` 동작을 확인하지 못했다.
4. **`rby1_resfit/executor/session.py`, `rby1_resfit/data/record_with_stages.py`, `rby1_resfit/tools/*` (미첨부)**: 저장소 전체 grep이 불가능하므로 첨부 외 모듈에서 SDK 명령 빌더, `send_action()`, `set_parameter()`, `disconnect()`를 직접 호출하는 우회 경로가 없는지 확인하지 못했다.
5. **`rby1_resfit/executor/kinematics.py`, `rby1_resfit/executor/stage_detector.py`, `rby1_resfit/executor/pi05_client.py` (미첨부)**: `finite()`의 예외 타입, `ModelM.arms`/`target`/`fk`/`features`의 감쇠(damping) 및 인덱스 매핑, `Rule.__post_init__` 검증, `Pi05.__init__`의 `timeout_ms > 0` 검증 여부를 확인하지 못했다.
6. **`rby1-sdk`의 `CancelControl()` 및 `RobotCommandStream::Cancel()` 구현체 (미첨부)**: 이미 제어가 취소되었거나 idle인 상태에서 `CancelControl()`이 `true`/`false` 중 무엇을 반환하는지, 그리고 제어 취소 후 `stream.cancel()`이 예외를 던지는지 확인하지 못했다(`F1-05`의 근거).

---

## 7. 재현 테스트 코드

### `F1-05` 재현 테스트 (이중 `cancel_control()` 시 2회차 `False` 반환으로 F8이 `SystemFault`로 덮어씌워지는지 확인)

- **기대 결과**: 아래 두 테스트 중 `test_double_cancel_overwrites_f8_with_system_fault`에서 `HoldRby1.cancel()`이 `SystemFault`를 던지거나, `test_watchdog_close_raises_system_fault_when_already_cancelled`에서 `Watchdog.close()`가 `SystemFault`를 던지면(즉, `assertRaises(SystemFault)`가 통과하면) SDK `CancelControl()`이 비멱등(`False` 반환)일 때 정상 F8 정지가 `SystemFault`로 변질되는 결함이 재현된다.

```python
import multiprocessing as mp
import unittest
from types import SimpleNamespace

import numpy as np

from rby1_resfit.robot.hold_rby1 import HoldRby1
from rby1_resfit.safety.checks import Limits, SystemFault
from rby1_resfit.safety.watchdog import Watchdog, _monitor


def _make_limits():
    v14 = np.ones(14, dtype=np.float64)
    return Limits(
        torque=v14 * 5.0,
        current=v14 * 5.0,
        tracking=v14 * 0.5,
        step=v14 * 0.5,
        port_speed=0.2,
        right_min=np.array([-2.0, -2.0, -2.0]),
        right_max=np.array([2.0, 2.0, 2.0]),
        left_min=np.array([-0.2, -0.2, -0.2]),
        left_max=np.array([0.2, 0.2, 0.2]),
        slow_radius=0.03,
        margin=0.01,
        max_age=0.5,
        max_pause=0.5,
        over_insertion=0.002,
    )


class _NonIdempotentRobot:
    """첫 cancel_control()만 True, 이미 취소된 뒤 2회차 호출은 False를 반환하는 모형."""

    def __init__(self, *, already_cancelled=False):
        self.active = not already_cancelled

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def get_state(self):
        # 토크 한계 초과를 유도해 watchdog이 F8(-1) 정지를 수행하도록 함
        return SimpleNamespace(
            torque=np.full(26, 20.0),
            gravity=np.zeros(26),
            current=np.zeros(26),
        )

    def cancel_control(self):
        if not self.active:
            return False
        self.active = False
        return True


def _connect_already_cancelled(_address):
    return _NonIdempotentRobot(already_cancelled=True)


class TestF105DoubleCancel(unittest.TestCase):
    def test_hold_rby1_cancel_after_watchdog_cancel_raises_system_fault(self):
        robot_sdk = _NonIdempotentRobot(already_cancelled=False)
        # 1) Watchdog이 먼저 cancel_control() 성공
        self.assertTrue(robot_sdk.cancel_control())

        # 2) 이어서 episode_runner finally: env.stop() -> HoldRby1.cancel() 호출
        hold = object.__new__(HoldRby1)
        hold._robot = robot_sdk
        hold._stream = SimpleNamespace(cancel=lambda: None)

        # 결함 재현: 이미 정지된 제어인데도 SystemFault를 던져 F8 반환을 덮어씀
        with self.assertRaises(SystemFault):
            hold.cancel()

    def test_watchdog_cancel_after_executor_cancel_sets_status_minus_3(self):
        limits = _make_limits()
        heartbeat = mp.Value("d", 0.0)
        tick = mp.Value("d", 0.0)
        status = mp.Value("i", 0)
        disarm = mp.Event()
        interrupt = mp.Event()

        # 실행기가 이미 cancel_control()을 끝낸 상태에서 watchdog이 과부하를 감지해 cancel_control() 호출
        _monitor("mock", limits, _connect_already_cancelled, heartbeat, tick, status, disarm, interrupt)

        # 결함 재현: 정상 과부하 정지(-1) 대신 -3(정지 실패)이 되어 Watchdog.close()가 SystemFault 발생
        self.assertEqual(status.value, -3)


if __name__ == "__main__":
    unittest.main()
```

### `F1-13` 재현 테스트 (`episode_runner.collect()`가 `timeout_ms <= 0`인 `Pi05` 클라이언트를 허용하는지 확인)

- **기대 결과**: (1) `test_pi05_accepts_nonpositive_timeout`에서 `Pi05`가 `timeout_ms=-1`을 거부하지 않고 생성되거나, (2) `test_collect_accepts_nonpositive_timeout_ms`에서 `collect()`가 `timeout_ms=-1` 체크를 통과해 timeout 에러(`"Require a checkpoint-bound client..."`)가 아닌 이후 단계(`observe` 호출)까지 진행하면 결함이 재현된다.

```python
import unittest
from types import SimpleNamespace

import numpy as np

from rby1_resfit.executor.episode_runner import collect
from rby1_resfit.executor.pi05_client import Pi05
from rby1_resfit.safety.checks import Limits, Rejected


def _make_limits():
    v14 = np.ones(14, dtype=np.float64)
    return Limits(
        torque=v14 * 5.0,
        current=v14 * 5.0,
        tracking=v14 * 0.5,
        step=v14 * 0.5,
        port_speed=0.2,
        right_min=np.array([-2.0, -2.0, -2.0]),
        right_max=np.array([2.0, 2.0, 2.0]),
        left_min=np.array([-0.2, -0.2, -0.2]),
        left_max=np.array([0.2, 0.2, 0.2]),
        slow_radius=0.03,
        margin=0.01,
        max_age=0.5,
        max_pause=0.5,
        over_insertion=0.002,
    )


class _SentinelError(RuntimeError):
    pass


class _DummyEnv:
    is_mock = False
    allow_real = True

    def watchdog_active(self):
        return True

    def observe(self):
        # timeout_ms 검증(episode_runner.py:108)을 통과해 루프에 진입했음을 알리는 센티넬
        raise _SentinelError("passed real-mode timeout gate with timeout_ms <= 0")

    def step(self, command):
        raise AssertionError("not reached")

    def stop(self):
        pass


class TestF113NonPositiveTimeout(unittest.TestCase):
    def test_collect_passes_timeout_gate_when_timeout_ms_is_negative(self):
        fake_pi05 = object.__new__(Pi05)
        fake_pi05.checkpoint_id = "ckpt-1"
        fake_pi05.timeout_ms = -1  # PyZMQ 무한 대기 값

        policy = SimpleNamespace(infer=fake_pi05, latency=0.0, reset=lambda: None)
        learner = SimpleNamespace(
            updates=0,
            config=SimpleNamespace(rotation_axes=(), scale=(0.002, 0.002, 0.003), clip_q=0.02),
        )

        # 기대(정상): Rejected("Require a checkpoint-bound client...") 발생
        # 결함 시: _SentinelError 발생 (timeout_ms <= 0 검사를 통과함)
        with self.assertRaises(Rejected) as ctx:
            collect(
                _DummyEnv(),
                policy,
                learner,
                model=None,
                port=SimpleNamespace(id="p0"),
                limits=_make_limits(),
                mode="base_only",
                rng=np.random.default_rng(0),
                episode_id="ep-1",
                checkpoint_id="ckpt-1",
                real=True,
            )
        self.assertIn("timeout", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
```

