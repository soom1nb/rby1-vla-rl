---
reviewer: gemini (gemini-4-neon-high, agy)
type: blind
tag: area_G
date: 20261215
inputs: [docs/crossval/CODEMAP.md docs/crossval/reviews/_inputs/rby1_resfit/executor/episode_runner.py docs/crossval/reviews/_inputs/rby1_resfit/executor/rby1_env.py docs/crossval/reviews/_inputs/rby1_resfit/executor/pi05_client.py docs/crossval/reviews/_inputs/rby1_resfit/executor/exchange.py docs/crossval/reviews/_inputs/rby1_resfit/rl/learner_service.py docs/crossval/reviews/_inputs/rby1_resfit/tools/episode_logger.py docs/crossval/reviews/_inputs/rby1_resfit/robot/hold_rby1.py docs/crossval/reviews/_inputs/rby1_resfit/robot/reader.py docs/crossval/reviews/_inputs/rby1_resfit/safety/watchdog.py docs/crossval/reviews/_inputs/rby1_resfit/executor/session.py docs/crossval/reviews/_prompts/ref/openpi_zmq_policy_server.txt]
---

## 1. 요약

- **심각도별 개수**: P0 5건, P1 5건, P2 5건, P3 0건 (총 15건)
- **실로봇 RL 진입 가능 여부**: **불가** — chunk 추론 후 `pace()` 0 ms 스킵으로 인한 2-step 명령 버스트·즉시 관측 결함(`G-02`), `full_task` 이중 추론의 `hold_time=1.0 s` 초과 가능성(`G-01`), 합성 `timestamp`에 의한 카메라 동결 검사 우회(`G-03`), watchdog-송신 경합 시 F8 폐기(`G-04`), 스텝 1+에서 `zero_required`/비정상 residual 위반의 F8 은폐(`G-05`)가 해결되기 전에는 실기 투입이 위험하고 학습 데이터도 왜곡된다.

---

## 2. 지적 표

| ID | 심각도 | 영역(A~J) | 위치(file:line) | 문제 | 근거 | 확인 수준 | 제안 수정 |
|---|---|---|---|---|---|---|---|
| G-01 | P0 | G | `rby1_resfit/executor/episode_runner.py:167-197`, `rby1_resfit/executor/episode_runner.py:237` | `full_task=True`에서 chunk 추론 직후 정렬 게이트가 켜지면 한 스텝에 `policy.action()`이 연속 2회 실행되나 2차 지연만 검사하고 중간에 watchdog heartbeat까지 갱신해 총 명령 공백이 `limits.max_pause`와 `hold_time=1.0 s`를 넘길 수 있음. 또한 `check(..., pause=policy.latency)`가 1차 지연·재관측·`learner.act()` 시간을 누락함. | `episode_runner.py:167` 1차 추론 후 `176` `env.observe()`가 `rby1_env.py:92` `self.beat()`를 호출해 watchdog 타이머를 리셋함. 이어 `184-187`에서 `policy.reset()` 후 2차 `policy.action()` 호출 시 `pi05_client.py:132`가 `self.latency = 0.0`으로 덮어써 `190`·`237`이 `L1 + L2`가 아닌 `L2`만 검사함. | `[정적 확인]` | 직전 `_send()` 이후 누적 공백 `total_pause`를 추적해 2차 추론 전·후 모두 `limits.max_pause` 및 `hold_time` 미만인지 검사하고, `check(..., pause=total_pause)`로 실제 명령 공백 전체를 검증. 여유 부족 시 2차 추론 대신 다음 틱 이연 또는 `SystemFault`. |
| G-02 | P0 | G | `rby1_resfit/executor/rby1_env.py:108-110`, `rby1_resfit/executor/rby1_env.py:160-169` | chunk 추론 등으로 지연(`delay <= 0`)되면 `Rby1Env.pace()`가 대기 없이 즉시 반환하고 `_tick = now`로 설정해, (1) 명령 송신 직후 0 ms 시점에 `observe()`를 실행해 `SystemFault("no fresh robot state")` 또는 미반영 상태 기록을 유발하고, (2) 다음 스텝 명령을 ~수 ms 간격으로 연속 송신(2-step burst)함. | `rby1_env.py:108-110`은 `_send()` → `pace()` → `observe()` 순서임. `163-168`에서 `delay <= 0`이면 `sleep()` 없이 `_tick = now`만 설정하므로 `a_t` 송신 직후 0 ms 만에 `observe()`가 실행되고(직전 `episode_runner.py:176` 재관측 후 `count == self._count` 위험), 다음 루프 `t+1`의 `_send(a_{t+1})`가 CPU 연산 수 ms 직후 실행돼 주석(`never burst`)과 반대로 2연속 송신이 발생함. | `[정적 확인]` | `delay <= 0` 분기에서 `self._tick = now + self.period`로 재설정하고 `self.sleep(self.period)`를 수행해 방금 송신한 명령이 1/30 s 동안 실행된 뒤 관측·다음 송신이 이뤄지도록 수정. |
| G-03 | P0 | G | `rby1_resfit/executor/rby1_env.py:33`, `rby1_resfit/executor/rby1_env.py:84`, `rby1_resfit/executor/rby1_env.py:100` | `Observation.timestamp`가 실제 카메라 프레임/텔레메트리 취득 시각이 아니라 `clock() - 1/30`으로 합성되어, 비동기 카메라 동결·오래된 캐시 프레임이나 지연된 텔레메트리를 `limits.max_age` 안전 검사가 탐지하지 못함. | `episode_runner.py:24-25`는 `timestamp`를 카메라 포함 가장 오래된 입력의 monotonic 취득 시각으로 정의하지만, `rby1_env.py:84, 100`은 `get_observation()` 호출 직전 시각에서 고정 상수 `CAMERA_AGE = 1/30`을 뺀 값만 반환함. `async_read`가 동결 프레임을 즉시 반환하면 `age`가 항상 ~33 ms로 통과함. | `[정적 확인]` | 3대 카메라 프레임의 실제 monotonic 취득 시각과 `sample`의 수신 monotonic 시각 중 최솟값을 `Observation.timestamp`로 기록하고, 프레임 타임스탬프 미갱신 시 `SystemFault` 발생. |
| G-04 | P0 | G | `rby1_resfit/robot/hold_rby1.py:120-123`, `rby1_resfit/executor/rby1_env.py:149-155`, `rby1_resfit/executor/episode_runner.py:303-310`, `rby1_resfit/robot/hold_rby1.py:133-141` | 독립 watchdog이 부하 초과(`status=-1`) 또는 `s` 정지(`status=2`)로 `cancel_control()`을 실행한 시점이 `Rby1Env._send()`의 `watchdog.require()` 통과 직후~`HoldRby1._send_arms()`의 `send_command()`와 겹치면, `send_command()`가 `SystemFault`를 발생시켜 F8 안전 정지가 무효(`x`)로 폐기됨. `HoldRby1.cancel()` 중복 호출 예외/`False`도 F8을 덮어쓸 위험이 있음. | `rby1_env.py:150` 통과 후 `hold_rby1.py:120` 실행 사이 별도 프로세스 watchdog(`watchdog.py:42-53`)이 `cancel_control()`을 호출하면 스트림이 취소되어 `hold_rby1.py:123`이 `SystemFault`를 던지고 `episode_runner.py:303-304`가 그대로 전파함(§2 위반: 안전 정지는 F8 보상 0으로 버퍼 기록). `rby1-sdk` 실제 반환값 미첨부로 `[의심]`. | `[의심]` | `Rby1Env._send()`에서 `send_action()` 중 `SystemFault` 발생 시 `self.watchdog.require()`를 먼저 재확인해 watchdog이 이미 `Rejected` 상태면 `Rejected`(F8)를 우선 발생. `HoldRby1.cancel()`도 이미 취소된 스트림의 `stream.cancel()`/중복 `cancel_control()`을 F8 보존하도록 처리. |
| G-05 | P0 | H/C | `rby1_resfit/executor/episode_runner.py:217-227`, `rby1_resfit/executor/episode_runner.py:305-310` | 첫 명령 송신 이후(`t >= 1`, `applied` 비어있지 않음)에 `zero_required` 위반(비영 residual)이나 `invalid residual`(오른팔·그리퍼 변조, `clip_q` 초과)이 발생해도 `Rejected`로 잡혀 예외 중단 없이 정상 F8 에피소드로 기록·반환됨. | `episode_runner.py:218, 227`이 `Rejected`를 발생시키고, `305-310` `except Rejected`는 `applied`가 비어있지 않으면 `outcome = "F8"`로 변환해 `Episode`를 반환함. `zero` 단계(`zero_required=True`)나 `train` 중 소프트웨어 버그로 인한 잔차 위반이 무효화·중단되지 않음(§2 위반). | `[정적 확인]` | `episode_runner.py:218, 227`의 소프트웨어 불변식 위반은 `Rejected`가 아니라 `SystemFault` 또는 `RuntimeError`를 발생시켜 즉시 정지·무효 처리 및 단계 실패로 전파. |
| G-06 | P1 | G | `rby1_resfit/executor/episode_runner.py:153-156`, `rby1_resfit/executor/rby1_env.py:86-89`, `rby1_resfit/executor/rby1_env.py:189, 217, 227` | `Rby1Env.observe()`가 이전과 동일한 텔레메트리 시퀀스 번호(`count == self._count`)를 즉시 `SystemFault`로 거부하는데, `episode_runner.py:153-156`(`rule.n_on` 루프)과 `rby1_env.py:217→227→189`(`retreat()`→`move_joints()`)가 대기 없이 `observe()`를 연속 호출해 크래시 위험이 있음. 또한 `n_on` 루프에 30 Hz 주기가 없어 히스테리시스 시간이 무력화됨. | `rby1_env.py:86-89`에서 `count == self._count`이면 즉시 `SystemFault` 발생. `episode_runner.py:153-156`은 `pace()` 없이 `rule.n_on`회 `observe()` 호출, `rby1_env.py:217` `retreat()`는 `observe()` 직후 `move_joints()`를 호출해 `189`에서 다시 `observe()` 호출(`RecordingRby1.get_observation()` 블로킹 여부 미첨부로 `[의심]`). | `[의심]` | `episode_runner.py:153-156` 각 관측 사이에 1 제어 주기 대기해 실제 30 Hz 히스테리시스를 보장하고, `retreat()`가 이미 취득한 `obs`를 `move_joints()`에 넘기거나 `observe()`가 짧은 타임아웃 내 새 텔레메트리 샘플을 대기하도록 수정. |
| G-07 | P1 | G | `rby1_resfit/executor/rby1_env.py:85-96`, `rby1_resfit/executor/episode_runner.py:55` | `Rby1Env.observe()`가 `get_observation()`으로 16D `state`를 읽고 별도 호출 `resfit_latest()`로 26D `obs.q`를 읽어, 팔 이동 중 두 호출 사이에 비동기 텔레메트리 콜백이 갱신되면 `_validate()`의 `atol=1e-5` rad 불일치로 시도가 반복 중단될 수 있음. | `rby1_env.py:85-86`이 두 메서드를 순차 호출하고 `episode_runner.py:55`가 `np.allclose(state[:14], q[model.arms], atol=1e-5, rtol=0)`을 강제함. 0.01 rad/s 이동에서도 1 ms 차이면 `1e-5` rad를 초과(`recording_rby1.py` 미첨부로 스냅숏 고정 여부 미확인 → `[의심]`). | `[의심]` | `get_observation()`과 `resfit_latest()`가 단일 락/스냅숏에서 원자적으로 취득된 상태를 반환하도록 보장하거나, `state[:14]`를 `sample.arrays["position"][model.arms]`에서 직접 구성. |
| G-08 | P1 | G | `rby1_resfit/safety/watchdog.py:92-102` | `Watchdog.require()`가 `self.interrupt.is_set()`을 `status.value < -1`(`-3`: `cancel_control()` 실패, `-2`: 결함)이나 `not self.child.is_alive()`보다 먼저 검사해, watchdog 사망 또는 정지 실패가 `s` 키 입력에 가려져 `SystemFault` 대신 `Rejected`(F8)로 강등됨. | `watchdog.py:94-95`가 `self.status.value in (-1, 2) or self.interrupt.is_set()`을 최우선 평가함. `watchdog.py:31-35, 49-53`에서 `s` 입력 후 `cancel_control()`이 실패하면 `status.value = -3`이 되지만 `interrupt`가 set 상태여서 `require()`가 `Rejected`를 던짐. | `[정적 확인]` | `require()`에서 `self.status.value < -1`을 가장 먼저 검사해 `SystemFault`를 발생시키고, `interrupt.is_set()` 분기는 `status.value >= -1`인 경우에만 `Rejected`로 처리. |
| G-09 | P1 | G | `rby1_resfit/safety/watchdog.py:108-113`, `rby1_resfit/executor/rby1_env.py:130-133` | `Watchdog.close()`가 `self.child.join(2)` 타임아웃 후 자식 프로세스를 강제 종료하지 않고 참조만 버려, 로봇에 연결된 좀비 watchdog이 남아 후속 시도 중 heartbeat 만료로 `cancel_control()`을 호출할 수 있음. | `watchdog.py:111-113`은 `join(2)` 이후 `is_alive()`여도 `terminate()`/`kill()` 없이 `SystemFault`만 던지고, `rby1_env.py:131`은 이미 `self.watchdog = None`으로 참조를 제거함. | `[정적 확인]` | `join(2)` 후에도 `self.child.is_alive()`이면 `terminate()` → `join(1)` → 필요 시 `kill()`로 확실히 정리한 뒤 `SystemFault` 발생. |
| G-10 | P1 | G | `rby1_resfit/executor/exchange.py:175, 181-184, 221-224`, `rby1_resfit/executor/exchange.py:44-56, 71-83, 93-107` | (1) `Exchange.receive(..., timeout=...)`가 `RETRYABLE` 오류 발생 시 `deadline` 검사를 건너뛰고 `continue`해 타임아웃이 무시되고 무한 대기함. (2) `rsync` 호출에 SSH `ConnectTimeout`과 `subprocess.run(..., timeout=...)`이 없어 패킷 드롭 시 `abort()`에도 반응하지 않고 수 분간 블로킹됨. | `exchange.py:181-184, 221-224`의 `except RETRYABLE:`이 `time.sleep(retry); continue`만 실행해 `228`줄 `deadline` 검사를 우회함. `exchange.py:44-56`의 `rsync --timeout=10`은 TCP 연결 수립 정지를 제한하지 않으며 `self._run`에 `timeout` 미지정. | `[정적 확인]` | `RETRYABLE` 분기에서도 `deadline` 초과 시 `TimeoutError`를 발생시키고, `rsync`에 `-e "ssh -o ConnectTimeout=5 -o BatchMode=yes"` 및 `subprocess.run(..., timeout=...)`을 지정. |
| G-11 | P2 | G | `rby1_resfit/executor/pi05_client.py:75-89` | 매 chunk 요청(0.67 s 주기)마다 새 ZMQ `REQ` 소켓 생성·TCP `connect()`·종료를 반복해 매번 TCP 핸드셰이크·slow-start(3장 raw RGB 전송)·`TIME_WAIT` 오버헤드를 유발함. 또한 ZMQ 타임아웃 시 `SystemFault`가 아닌 `TimeoutError`를 발생시켜 결함 예외 체계가 불일치함. | `pi05_client.py:79-89`가 `_request()`마다 `with zmq.Context.instance().socket(zmq.REQ)` + `connect()`를 수행하고, `87-88`에서 `TimeoutError`를 던짐(`episode_runner.py:171`은 `SystemFault`). | `[정적 확인]` | `Pi05`에 영구 `REQ` 소켓을 유지하고 `zmq.Again`/오류 시에만 폐기·재연결하도록 변경. `episode_runner.py`에서 `policy.action()`의 `TimeoutError`를 `SystemFault`로 래핑. |
| G-12 | P2 | G | `rby1_resfit/executor/rby1_env.py:130-137` | 키 입력 콜백 스레드에서 실행되는 `Rby1Env.interrupt()`가 `self.watchdog`을 두 번 읽어, 메인 스레드의 `disarm()`과 경합 시 `AttributeError`가 발생할 수 있음. | `rby1_env.py:135-137` `if self.watchdog is not None: self.watchdog.interrupt.set()` 사이에 `131` `self.watchdog = None`이 끼어들면 `NoneType` 예외 발생. | `[정적 확인]` | `dog = self.watchdog; if dog is not None: dog.interrupt.set()`로 로컬 변수에 바인딩 후 접근. |
| G-13 | P2 | G | `rby1_resfit/executor/rby1_env.py:235-240, 260, 281` | `teleop_until_start()`에서 (1) 리더 리셋 대기 루프가 `operator.stopped`·`timeout` 및 `beat()`의 `Rejected`를 처리하지 않고, (2) 텔레옵 루프 내 `observe()`(`260`)와 `_send()`(`281`)가 `except Rejected` 밖에 있어 watchdog 정지 시 `self.stop()` 없이 예외가 이탈함. | `rby1_env.py:236-240`은 `operator.quit`만 검사하며 `272-280` `try/except Rejected`는 `check_reset`만 감쌈. `260`·`281`에서 `Rejected` 발생 시 `self._moving=True` 상태로 이탈. | `[정적 확인]` | 리더 리셋 대기에도 `stopped`·`timeout` 검사를 추가하고, 텔레옵 루프의 `observe()`·`_send()`까지 `try ... except Rejected`로 감싸 `self.stop()` 후 `"stop"` 반환. |
| G-14 | P2 | G | `rby1_resfit/executor/exchange.py:59-61, 207-217, 255-258`, `rby1_resfit/rl/learner_service.py:46-51, 76-77, 128-132` | `binding.json` 최초 쓰기(`exchange.py:208-210`)와 `run_id` 최초 쓰기(`learner_service.py:76-77`)가 비원자적이라 크래시 시 손상 파일이 남고(깨진 `binding.json`은 `211`에서 `RETRYABLE` 밖 `JSONDecodeError`로 영구 실패), `NamedTemporaryFile(delete=False)` 실패 시 임시 파일이 정리되지 않음. | `exchange.py:209` `pin.open("x")` 직접 쓰기 및 `211` `json.loads`가 `179` `try` 블록 바깥에 위치. `learner_service.py:47, 128`·`exchange.py:59, 215, 255`에 예외 시 `unlink` 정리 없음. | `[정적 확인]` | `binding.json`·`run_id`도 임시 파일+`fsync`+원자적 교체(또는 `os.link` 배타 생성)로 바꾸고 모든 `NamedTemporaryFile(delete=False)`에 실패 시 `unlink(missing_ok=True)` 추가. |
| G-15 | P2 | C/E | `rby1_resfit/executor/session.py:138-139` | `FullTaskPreview.propose()`가 게이트 비활성 시 `np.zeros(3, np.float32)`를 반환해 `rotation_axes`가 활성화된 actor 설정에서 스텝 간 `dx` 차원이 불일치함. | `session.py:139`는 차원 `3`을 하드코딩한 반면 `episode_runner.py:214`는 `np.zeros(len(limit), np.float32)`를 사용함. | `[정적 확인]` | `n = len(self.actor.config.scale) if self.actor is not None else 3`으로 영벡터 차원을 일치시킴. |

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
| 30 Hz 루프에서 블로킹 I/O(디스크 저장, 네트워크, 로그)가 제어 주기를 막지 않는가 | 확인함 (결함 있음: G-01, G-02, G-06, G-11) | 정적 읽기 (`episode_runner.py`, `rby1_env.py`, `pi05_client.py`, `episode_logger.py`, `hold_rby1.py`, `session.py`). 영상 인코딩은 별도 스레드 `put_nowait`로 비블로킹 확인, 단 `learner.act()` CPU 실행 시간 및 `RecordingRby1` 내부 I/O는 미첨부로 미확인. |
| 관측 지연·추론 timeout 처리. chunk 요청 중 정지 시간이 hold 1 s보다 짧게 보장되는가 | 확인함 (결함 있음: G-01, G-03, G-04, G-07, G-08, G-09, G-11) | 정적 읽기 (`episode_runner.py`, `rby1_env.py`, `pi05_client.py`, `watchdog.py`, `hold_rby1.py`, `openpi_zmq_policy_server.txt`). `limits.max_pause < 1.0` 강제 및 실제 설정값은 `safety/config.py`·`configs/safety.yaml` 미첨부로 미확인. |
| 체크포인트 교체가 원자적인가(임시 파일 → rename). 1 에피소드 지연 시 actor가 반쯤 쓰인 파일을 읽을 수 있는가 | 부분 확인 (스냅숏 경로는 원자성·SHA256 검증 확인; 기타 결함 있음: G-10, G-14) | 정적 읽기 (`learner_service.py`, `exchange.py`). `actor/ep*.pt` + `latest.json` 교체와 `online/*.npz` 동기화는 원자적임. 단, `Trainer.save()`(`ckpt/ep*.pt`)와 `Episode.save()`(`online/*.npz`) 원자성은 `rl/train.py`·`rl/replay.py` 미첨부로 미확인. |

---

## 6. 확인하지 못한 것과 이유

- **`rby1_resfit/safety/config.py`, `rby1_resfit/safety/checks.py`, `configs/safety.yaml`** (미첨부): `limits.max_pause < 1.0`(`hold_time`) 강제 여부, `check()`/`check_reset()`의 `age`·`pause` 판정식, 실제 `max_pause`·`max_age`·토크/전류 임계값을 확인하지 못함.
- **`rby1_resfit/robot/recording_rby1.py` 및 `rby1-lerobot` (`lerobot_robot_rby1/rby1.py`)** (미첨부): `get_observation()`이 새 텔레메트리를 블로킹 대기하는지 및 `resfit_latest()`와 동일 스냅숏을 공유하는지(`G-06`, `G-07`), 카메라 비동기 읽기 구현, `send_action()`의 그리퍼 송신 경로를 확인하지 못함.
- **`rby1-sdk` 소스 (`robot.cpp`, `robot.h`)** (미첨부): `send_command()`의 블로킹·타임아웃 특성, watchdog이 이미 `cancel_control()`을 호출한 뒤 `send_command()`·`stream.cancel()`·`cancel_control()`의 실제 반환값/예외(`G-04`), `get_state()`의 네트워크 블로킹 여부를 확인하지 못함.
- **`rby1_resfit/executor/robot_run.py`** (미첨부): `env.arm()`/`disarm()`과 `EpisodeVideo.__exit__()`·`ep.save()`·운영자 입력 대기 간의 중첩 순서(에피소드 종료 후 영상 flush 중 watchdog heartbeat 만료 여부), `TimeoutError`와 `SystemFault`의 상위 처리 차이를 확인하지 못함.
- **`rby1_resfit/rl/train.py`, `rby1_resfit/rl/replay.py`, `rby1_resfit/rl/learner.py`, `rby1_resfit/rl/retention.py`** (미첨부): `Trainer.save()`(`ckpt/ep*.pt`) 및 `Episode.save()`(`online/*.npz`)의 원자적 쓰기 여부, `Learner.act()` CPU 추론 지연(30 Hz 예산 초과 여부), `retention.prune()`의 동시성 안전성을 확인하지 못함.
- **`rby1_resfit/executor/stage_detector.py`** (미첨부): `Rule.n_on` 기본값과 히스테리시스 세부 구현을 확인하지 못함.

---

## 7. 재현 테스트 코드

### G-04 재현 테스트 (watchdog `cancel_control`과 `_send` 경합 시 F8이 `SystemFault`로 오분류)

- **기대 결과**: `test_watchdog_overload_during_send_recorded_as_f8`에서 `collect()`가 `SystemFault`를 발생시켜 테스트가 실패하면 결함이 재현된 것이다(정상이라면 `Episode`를 반환하고 `failure_code == "F8"`, `reward[-1] == 0`이어야 함).

```python
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from rby1_resfit.executor.episode_runner import collect
from rby1_resfit.executor.pi05_client import CAMERAS, JOINTS
from rby1_resfit.executor.rby1_env import Rby1Env
from rby1_resfit.safety.checks import Rejected, SystemFault


class _FakeWatchdog:
    def __init__(self):
        self.status = SimpleNamespace(value=1)
        self.interrupt = SimpleNamespace(set=lambda: None, is_set=lambda: False)
        self.tripped = False

    def arm(self):
        pass

    def close(self):
        pass

    def beat(self):
        self.require()

    def require(self):
        if self.tripped:
            raise Rejected("Operator stop or joint load limit exceeded")


class _FakeOperator:
    alive = True
    stopped = False
    quit = False
    on_stop = None

    def outcome(self):
        return ""


class _RaceRobot:
    """Mimics HoldRby1._send_arms returning SystemFault when watchdog cancels mid-send."""

    is_connected = True
    hold_time = 1.0

    def __init__(self, dog: _FakeWatchdog):
        self.dog = dog
        self.count = 0
        self.sends = 0
        self.last_cmd = np.zeros(16, dtype=np.float32)

    def get_observation(self):
        self.count += 1
        raw = {k: 0.0 for k in JOINTS}
        for c in CAMERAS:
            raw[c] = np.zeros((16, 16, 3), dtype=np.uint8)
        return raw

    def resfit_latest(self):
        z = np.zeros(26, dtype=np.float32)
        sample = SimpleNamespace(arrays={"position": z, "torque": z, "gravity": z, "current": z})
        return sample, self.count

    def send_action(self, action):
        self.sends += 1
        self.last_cmd = np.array([action[k] for k in JOINTS], dtype=np.float32)
        if self.sends == 2:
            # Watchdog detects overload and cancels control right after require() passed.
            self.dog.tripped = True
            self.dog.status.value = -1
            raise SystemFault("Arm command not acknowledged")

    def resfit_take_command(self, names):
        return self.last_cmd.copy()

    def cancel(self):
        pass


class _FakePolicy:
    latency = 0.0
    infer = None

    def reset(self):
        pass

    def action(self, state, images):
        return np.zeros(16, dtype=np.float32)


class _FakeLearner:
    updates = 0
    config = SimpleNamespace(rotation_axes=(), scale=(0.01, 0.01, 0.01), clip_q=0.1)

    def act(self, state, base, img, pose, inv, rot, *, mode, rng):
        return base.copy(), np.zeros(3, dtype=np.float32)


class _FakeModel:
    arms = slice(10, 24)

    def fk(self, q):
        return np.eye(4)

    def features(self, q, base, port, axes):
        return np.zeros(6, np.float32), np.zeros((7, 6), np.float32), np.eye(3, dtype=np.float32)


class _FakeGate:
    active = True
    failure = ""

    def __init__(self, rule, require_regrasp=False):
        pass

    def update(self, state, err):
        return True


class TestG04WatchdogSendRace(unittest.TestCase):
    def test_watchdog_overload_during_send_recorded_as_f8(self):
        dog = _FakeWatchdog()
        robot = _RaceRobot(dog)
        now = [100.0]

        def clock():
            now[0] += 0.001
            return now[0]

        env = Rby1Env(
            robot,
            _FakeOperator(),
            mock=False,
            allow_real=True,
            commands=True,
            watchdog=lambda: dog,
            clock=clock,
            sleep=lambda _: None,
        )
        env.arm()
        env.is_mock = True  # bypass Pi05 isinstance check while keeping armed watchdog

        limits = SimpleNamespace(max_pause=0.5, max_age=1.0)
        port = SimpleNamespace(id="p0", error=lambda T: np.zeros(6, dtype=np.float32))

        with (
            patch("rby1_resfit.executor.episode_runner.check"),
            patch("rby1_resfit.executor.episode_runner.StageDetector", _FakeGate),
        ):
            ep = collect(
                env,
                _FakePolicy(),
                _FakeLearner(),
                _FakeModel(),
                port,
                limits,
                mode="eval",
                rng=np.random.default_rng(0),
                episode_id="ep_race",
                checkpoint_id="ckpt0",
                max_steps=5,
                rule=SimpleNamespace(n_on=1),
                real=False,
            )

        self.assertIsNotNone(ep)
        self.assertEqual(ep.failure_code, "F8")
        self.assertEqual(float(ep.reward[-1]), 0.0)
```

---

### G-06 재현 테스트 (비동기 캐시 로봇에서 `retreat()`→`move_joints()` 및 `rule.n_on > 1` 연속 `observe()` 시 `SystemFault`)

- **기대 결과**: 두 테스트 모두 `SystemFault("no fresh robot state with this observation")`를 일으키며 실패하면 결함이 재현된 것이다.

```python
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from rby1_resfit.executor.episode_runner import collect
from rby1_resfit.executor.pi05_client import CAMERAS, JOINTS
from rby1_resfit.executor.rby1_env import Rby1Env


class _CachedTelemetryRobot:
    """Async telemetry updates only when time advances by >= 10 ms (100 Hz)."""

    is_connected = True
    hold_time = 1.0

    def __init__(self, clock_box):
        self.clock_box = clock_box
        self.last_update = -1.0
        self.count = 0

    def _maybe_tick(self):
        if self.clock_box[0] - self.last_update >= 0.01:
            self.last_update = self.clock_box[0]
            self.count += 1

    def get_observation(self):
        self._maybe_tick()
        raw = {k: 0.0 for k in JOINTS}
        for c in CAMERAS:
            raw[c] = np.zeros((16, 16, 3), dtype=np.uint8)
        return raw

    def resfit_latest(self):
        self._maybe_tick()
        z = np.zeros(26, dtype=np.float32)
        return SimpleNamespace(arrays={"position": z, "torque": z, "gravity": z, "current": z}), self.count

    def send_action(self, action):
        pass

    def resfit_take_command(self, names):
        return np.zeros(16, dtype=np.float32)

    def cancel(self):
        pass


class _Operator:
    alive = True
    stopped = False
    quit = False
    on_stop = None

    def outcome(self):
        return ""


class _Model:
    arms = slice(10, 24)

    def fk(self, q):
        return np.eye(4)

    def features(self, q, base, port, axes):
        inv = np.zeros((7, 6), dtype=np.float64)
        inv[0, 2] = 1.0
        return np.zeros(6, np.float32), inv, np.eye(3, dtype=np.float64)


class _Gate:
    active = True
    failure = ""

    def __init__(self, rule, require_regrasp=False):
        pass

    def update(self, state, err):
        return True


class TestG06BackToBackObserve(unittest.TestCase):
    def _make_env(self):
        t = [10.0]

        def clock():
            t[0] += 0.0005  # 0.5 ms per call (< 10 ms telemetry period)
            return t[0]

        def sleep(dt):
            t[0] += dt

        robot = _CachedTelemetryRobot(t)
        return Rby1Env(
            robot,
            _Operator(),
            mock=True,
            allow_real=False,
            commands=True,
            clock=clock,
            sleep=sleep,
        )

    def test_retreat_back_to_back_observe_fails_without_wait(self):
        env = self._make_env()
        port = SimpleNamespace(id="p0", error=lambda T: np.zeros(6, dtype=np.float64))
        limits = SimpleNamespace(
            left_min=np.array([-0.1, -0.1, -0.1]),
            left_max=np.array([0.1, 0.1, 0.1]),
        )
        with patch("rby1_resfit.executor.rby1_env.check_reset"):
            reason = env.retreat(_Model(), port, limits, distance=0.05, speed=0.1)
        self.assertEqual(reason, "")

    def test_collect_n_on_gt_1_fails_without_pacing(self):
        env = self._make_env()
        port = SimpleNamespace(id="p0", error=lambda T: np.zeros(6, dtype=np.float64))
        limits = SimpleNamespace(max_pause=0.5, max_age=1.0)
        policy = SimpleNamespace(latency=0.0, reset=lambda: None, action=lambda s, i: np.zeros(16, np.float32))
        learner = SimpleNamespace(
            updates=0,
            config=SimpleNamespace(rotation_axes=(), scale=(0.01, 0.01, 0.01), clip_q=0.1),
            act=lambda *a, **kw: (np.zeros(16, np.float32), np.zeros(3, np.float32)),
        )
        with (
            patch("rby1_resfit.executor.episode_runner.check"),
            patch("rby1_resfit.executor.episode_runner.StageDetector", _Gate),
        ):
            ep = collect(
                env,
                policy,
                learner,
                _Model(),
                port,
                limits,
                mode="eval",
                rng=np.random.default_rng(0),
                episode_id="ep_non",
                checkpoint_id="ckpt0",
                max_steps=1,
                rule=SimpleNamespace(n_on=2),
                real=False,
            )
        self.assertIsNotNone(ep)
```

---

### G-07 재현 테스트 (`get_observation()`과 `resfit_latest()` 사이 텔레메트리 갱신 시 `_validate()` 실패)

- **기대 결과**: `test_telemetry_tick_between_get_observation_and_resfit_latest`에서 `ValueError("State and telemetry disagree")`가 발생해 테스트가 실패하면 결함이 재현된 것이다.

```python
import unittest
from types import SimpleNamespace

import numpy as np

from rby1_resfit.executor.episode_runner import _validate
from rby1_resfit.executor.pi05_client import CAMERAS, JOINTS
from rby1_resfit.executor.rby1_env import Rby1Env


class _MovingRobot:
    is_connected = True
    hold_time = 1.0

    def __init__(self):
        self.q = np.zeros(26, dtype=np.float32)
        self.count = 0

    def get_observation(self):
        raw = {k: float(self.q[10 + i]) if i < 14 else 0.0 for i, k in enumerate(JOINTS)}
        for c in CAMERAS:
            raw[c] = np.zeros((16, 16, 3), dtype=np.uint8)
        # Simulate one async telemetry callback arriving during camera reads (0.02 rad/s * 1 ms = 2e-5 rad).
        self.q[17] += 2e-5
        self.count += 1
        return raw

    def resfit_latest(self):
        z = np.zeros(26, dtype=np.float32)
        sample = SimpleNamespace(arrays={"position": self.q.copy(), "torque": z, "gravity": z, "current": z})
        return sample, self.count


class TestG07ObserveStateTelemetryRace(unittest.TestCase):
    def test_telemetry_tick_between_get_observation_and_resfit_latest(self):
        operator = SimpleNamespace(alive=True, stopped=False, quit=False, on_stop=None)
        env = Rby1Env(
            _MovingRobot(),
            operator,
            mock=True,
            allow_real=False,
            commands=False,
        )
        obs = env.observe()
        model = SimpleNamespace(arms=slice(10, 24))
        _validate(obs, model)
```

