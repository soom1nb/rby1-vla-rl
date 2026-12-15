---
reviewer: gemini (gemini-4-neon-high, agy)
type: blind
tag: area_E
date: 20261215
inputs: [docs/crossval/CODEMAP.md docs/crossval/reviews/_inputs/rby1_resfit/executor/stage_detector.py docs/crossval/reviews/_inputs/rby1_resfit/executor/episode_runner.py docs/crossval/reviews/_inputs/rby1_resfit/executor/session.py docs/crossval/reviews/_inputs/rby1_resfit/safety/config.py docs/crossval/reviews/_inputs/rby1_resfit/configs/safety.yaml docs/crossval/reviews/_inputs/rby1_resfit/data/precompute_base_actions.py docs/crossval/reviews/_inputs/rby1_resfit/executor/rby1_env.py docs/crossval/reviews/_inputs/rby1_resfit/executor/kinematics.py]
---

## 1. 요약

- **심각도별 개수**: P0 **3개**, P1 **7개**, P2 **3개**, P3 **0개** (총 13개; 영역 E 10개, 인접 영역 C 3개)
- **실로봇 RL 진입 가능 여부**: **불가 (No-Go)** — 시작 워밍업(`episode_runner.py:153-156`) 및 리셋 경로(`rby1_env.py:217,189`)의 무대기 연속 `observe()`가 `Rby1Env.observe()`의 신선도 검사와 충돌해 `SystemFault`를 유발하고, `full_task` 추론 중 게이트 활성화 시 2회 연속 chunk 추론이 `max_pause`·`hold_time_s(1.0 s)` 상한을 우회하며, `gate.empty: "off"` 허용 및 `gate.failure`의 `success` 덮어쓰기 등 핵심 게이트·종료 결함이 해소되지 않았다.

---

## 2. 지적 표

| ID | 심각도 | 영역(A~J) | 위치(file:line) | 문제 | 근거 | 확인 수준 | 제안 수정 |
|---|---|---|---|---|---|---|---|
| E-01 | P0 | E | `rby1_resfit/executor/episode_runner.py:153-156`, `rby1_resfit/executor/rby1_env.py:83-89` | 시도 시작 시 `for _ in range(rule.n_on)` 루프가 `pace()`/대기 없이 `env.observe()`를 연속 호출해 `SystemFault`를 유발하고 `n_on` 시간 디바운스를 무력화함 | `episode_runner.py:153-156`은 루프 내 지연 없이 `env.observe()`를 `n_on`(기본 3)회 연속 호출한다. `rby1_env.py:32,86-88`은 비동기 최신 프레임을 읽고 `count == self._count`이면 즉시 `SystemFault("no fresh robot state with this observation")`를 발생시킨다. 텔레메트리 갱신 주기보다 `get_observation()`이 빠르면 2번째 호출에서 즉시 실패하며, 갱신이 빠르더라도 30 Hz 3스텝(100 ms)이 아니라 수 ms 내 3회 읽어 히스테리시스가 무력화된다. 또한 `start_check`·`video(..., 0)`가 `n_on`회 중복 호출되고 `full_task=True`에서도 불필요하게 실행된다. | `[의심]` | `full_task=False`일 때 시작 관측 사이에 30 Hz `pace()`(또는 새 샘플 대기)를 두고, `full_task=True`에서는 시작 시 1회만 `env.observe()`하도록 분리한다. `start_check`와 초기 `video` 기록은 최종 시작 관측에 1회만 수행한다. |
| E-02 | P0 | E | `rby1_resfit/executor/episode_runner.py:167-198,237`, `rby1_resfit/safety/config.py:186-188` | `full_task`에서 chunk 추론 중 게이트가 켜지면 2회 연속 chunk 추론이 수행되는데, 누적 pause가 아니라 2차 latency만 검사해 `max_pause`와 `hold_time_s(1.0 s)`를 초과할 수 있음 | `config.py:186-188`은 단일 chunk 정지가 1.0 s hold 만료 전에 끝나도록 `max_pause_s <= hold_time_s - 0.3`(최대 0.7 s)을 강제한다. 그러나 `episode_runner.py:167`에서 1차 추론(예: 0.6 s < 0.7 s) 후 `max_age` 재관측(`173-180`)에서 `gate.active`가 `False→True`가 되면 `185-187`에서 `policy.reset()` 후 2차 추론(예: 0.6 s < 0.7 s)을 즉시 재요청한다. `189`와 `237`(`check(..., pause=policy.latency)`) 모두 2차 호출의 `policy.latency`만 검사하므로 총 정지 1.2 s > `max_pause_s` 및 `hold_time_s(1.0 s)`를 놓친다. | `[정적 확인]` | 1차 추론 시작 시각부터 명령 송신 직전까지의 **누적** `pause`를 계산해 `189`와 `237`의 `check()`에 전달하고, `total_pause >= limits.max_pause`이면 `SystemFault`로 즉시 중단한다. |
| E-03 | P1 | E | `rby1_resfit/executor/stage_detector.py:18-21,32-33`, `rby1_resfit/safety/config.py:155-159`, `rby1_resfit/configs/safety.yaml:33` | `gate.empty: "off"`(`None`)가 실로봇 승인 경로에서도 허용되어, 그리퍼가 닫힌 상태에서의 커넥터 낙하(`F2`)가 전혀 감지되지 않음 | `stage_detector.py:32-33`에서 `holding(left)`는 `left < self.close and (self.empty is None or left > self.empty)`다. 그리퍼가 닫힘 명령(`0.0`)을 유지한 채 커넥터가 미끄러져 빠지면 조(jaw)가 `0.0` 쪽으로 더 닫히므로 `left < close`가 계속 참이 되어 `empty is None`일 때 낙하(`F2`)가 영원히 미감지된다. 그럼에도 `safety.yaml:33`은 측정 전 `"off"`를 안내하고 `config.py:156,81-83`은 `"off"`를 `None`으로 통과시킨다. | `[정적 확인]` | 실로봇 `train`/`eval`/`ab`/`full` 단계에서는 `rule.empty is None`을 거부하거나, 파일럿 시연의 파지값으로 `gate.empty`를 실측·승인하도록 `require_approval()` 또는 `robot_run.py` 단계 검사에서 강제한다. |
| E-04 | P0 | C | `rby1_resfit/executor/rby1_env.py:86-88,189,203,217,227` | 리셋 경로(`retreat` → `move_joints`, `retreat` → `ready`)가 대기 없이 `self.observe()`를 연속 호출해 `SystemFault`로 리셋이 중단됨 | `rby1_env.py:217`의 `retreat()`는 `self.observe()`로 `self._count`를 갱신한 직후 `227`에서 `self.move_joints()`를 호출하고, `move_joints()`는 `189`에서 즉시 `self.observe()`를 다시 호출한다. 또한 `move_joints()`는 루프 말미 `203`의 `self.observe()` 직후 종료하므로, 이어서 `ready()`를 호출하면 `189`의 `self.observe()`가 대기 없이 재실행된다. `87-88`에서 `count == self._count`이면 `SystemFault`가 발생한다. | `[의심]` | `move_joints()`가 선택적 초기 `obs`를 인자로 받도록 하여 `retreat()`의 `obs`를 재사용하고, 연속 이동(`retreat`→`ready`) 사이에는 `self.pace()`(또는 새 상태 대기) 후 관측한다. |
| E-05 | P1 | E | `rby1_resfit/executor/episode_runner.py:173-197,284` | `max_age` 재관측 경로에서 한 제어 스텝에 `gate.update()`가 2~3회 호출되어 `n_on`·`n_off`·`phase` 히스테리시스가 왜곡됨 | 정상 스텝에서는 `284`에서 스텝당 1회 `gate.update()`를 호출한다. 반면 chunk 추론 등으로 `time.monotonic() - obs.timestamp >= limits.max_age`가 참이 되면 `180`(및 게이트 활성화 시 `194`)에서 추가 호출이 발생해, 같은 스텝(새 명령 송신 전)에서 상태 카운터(`_stable`, `_on`, `_dropped`, `_far`)가 2~3회 누적된다. | `[정적 확인]` | `max_age` 재관측 시에는 내부 카운터를 중복 누적하지 않도록 별도 무상태 점검(또는 스텝당 1회만 카운터 갱신)으로 분리한다. |
| E-06 | P1 | E | `rby1_resfit/executor/episode_runner.py:251-255,284,297-298,317-320` | `gate.failure`가 운영자 `success` 판정을 덮어쓰고(`n_off=5`≈0.17 s), `full_task`에서 마지막 스텝 게이트 활성화 또는 게이트 미발동 성공 시 `ValueError`로 유효 시도가 폐기됨 | ① `297-298`의 `if gate.failure and outcome != "F8": outcome = gate.failure` 때문에 체결 직후 정책이 왼손을 열거나 약간 물러나면 인간 반응 시간보다 짧은 5틱(0.17 s) 만에 `F2`/`F4`가 래치되어 운영자 `"success"`(및 `F3`/`F5`/`F6`)를 실패로 덮어쓴다(반면 `EndAttempt` 경로 `251-255`는 `297`을 거치지 않아 비일관적). ② `317-320`은 `outcome == "success"`일 때 `alignment_step is None or alignment_step >= len(applied)`이면 `ValueError`를 발생시킨다. `full_task`에서 마지막 스텝 `284`에 게이트가 켜진 직후 `success`가 들어오면 `alignment_step`은 다음 틱 `166`에 설정되므로 아직 `None`이어서 성공 시도가 무효(`x`) 예외로 폐기되며, `base_only` 전체 작업에서 게이트 조건 미충족 상태로 성공해도 평가에서 탈락해 성공률이 하향 편향된다. | `[정적 확인]` | ① 운영자의 명시적 `"success"`(및 명시적 실패 코드) 입력은 `gate.failure`로 덮어쓰지 않도록 우선순위를 정리한다. ② `full_task`의 `base_only`에서는 `alignment_step` 부재를 에러로 보지 말고, `eval`에서도 마지막 스텝 `gate.active` 전환 경계를 고려해 `notes`에 경고만 남기거나 별도 집계한다. |
| E-07 | P1 | E | `rby1_resfit/data/precompute_base_actions.py:37-41,148-157` | 시연 `a_base` 사전계산이 `--safety` 미지정 시 기본 `Rule()`을 무음 사용하고, 그리퍼 `[0, 1]` 범위 검증과 `boundary` 이후 `gate.failure` 오탐 검증을 생략함 | ① `148,153-157`에서 `--safety`가 선택 인자여서 미지정 시 `safety.yaml` 대신 기본 `Rule()`(`empty=None`)로 `manifest.json`을 생성한다(사양 "`safety.yaml` 필수" 위반 위험 및 온라인 규칙 불일치). ② `37-41`은 `episode_runner.py:57`과 달리 `state[14:]`의 `[0, 1]` 범위 검사가 없어 비정규화·반전 데이터가 무음 통과한다. ③ `40-41`은 `boundary is None`일 때만 `gate.update()`를 호출하므로, 설정된 `Rule`(`close`/`empty`/`far`/`n_off`)이 성공 시연의 정렬 구간에서 `F2`/`F4`를 오탐하는지 전혀 검증하지 못한다. | `[정적 확인]` | `--safety`를 필수 인자로 변경하고, `convert_episode`에 `0 <= state[14:] <= 1` 검사를 추가하며, `boundary` 이후에도 `gate.update()`를 계속 실행해 성공 시연 중 `gate.failure`가 발생하면 경고를 남기거나 거부한다. |
| E-08 | P1 | E | `rby1_resfit/executor/rby1_env.py:170-174` | `grip_target()`이 닫힘/열림 판별 경계를 `0.5`로 하드코딩해 `safety.yaml`의 `gate.close`/`gate.opened`와 불일치함 | `rby1_env.py:174`는 `self._grip is None`일 때 `state[14:] < 0.5`이면 `0.0`, 아니면 `1.0`을 반환한다. 방향(`1=열림, 0=닫힘`)은 일관되나, 커넥터 두께 때문에 파지 측정값이 `0.5` 이상(예: `0.55`, `gate.close=0.65, gate.opened=0.85`)이면 첫 리셋에서 `1.0`(완전 개방)을 명령해 커넥터를 낙하시킨다. | `[정적 확인]` | `Rby1Env`가 `Rule`(또는 `0.5 * (rule.close + rule.opened)`)을 전달받아 `grip_target()`의 경계값으로 사용한다. |
| E-09 | P1 | E | `rby1_resfit/executor/session.py:138-142` | `FullTaskPreview.propose()`가 게이트 비활성 시 `dx`를 3차원으로 하드코딩해 회전 residual 활성화 시 출력 차원이 불일치함 | `episode_runner.py:121,214`는 `np.zeros(len(limit), np.float32)`로 `3 + len(rotation_axes)` 차원을 맞추지만, `session.py:139`는 `np.zeros(3, np.float32)`를 고정 반환한다. `rotation_axes`가 켜진 actor에서는 게이트 비활성 구간 `(3,)`과 활성 구간 `(3+k,)`가 섞여 호출부의 `np.stack` 등이 실패한다. | `[정적 확인]` | `session.py:139`에서 `dim = 3 if self.actor is None else len(self.actor.config.scale)`를 사용해 `np.zeros(dim, np.float32)`를 반환한다. |
| E-10 | P2 | E | `rby1_resfit/executor/episode_runner.py:57-58` | `_validate()`의 그리퍼 `[0, 1]` 검사가 공차 없이 `ValueError`를 발생시켜 엔코더 미세 오버슈트 시 시도가 무효화될 수 있음 | `episode_runner.py:57-58`은 `state[14:] < 0` 또는 `> 1`이면 예외(`ValueError`)를 던져 시도를 무효(`x`) 중단한다. `rby1_env.py:91`은 `robot.get_observation()` 값을 클리핑하지 않으므로, 하위 플러그인(`hold_rby1.py`/`rby1-lerobot`, 미첨부)이 정규화 값을 `[0, 1]`로 클리핑하지 않으면 `-1e-4`나 `1.0001` 같은 기구단 오차로도 시도가 중단된다. | `[의심]` | `hold_rby1.py`에서 정규화 클리핑 여부를 확인하고, `_validate`에는 작은 센서 공차(예: `[-0.02, 1.02]` 허용 후 `[0, 1]` 클리핑) 또는 하위 어댑터 클리핑 계약을 명시한다. |
| E-11 | P2 | E | `rby1_resfit/executor/stage_detector.py:25,32-33,66-74` | `Rule`이 `close == 0.0`을 허용해 `holding()`이 항상 거짓이 될 수 있으며, 그리퍼 판정에 값 히스테리시스(데드밴드)가 없음 | `stage_detector.py:25`의 `0 <= self.close < self.opened <= 1`은 `close = 0.0`을 허용하지만, `33`의 `left < self.close`는 `[0, 1]` 입력에서 영원히 거짓이 된다. 또한 거리는 `near(0.05) < far(0.08)`의 공간 히스테리시스를 두면서, 그리퍼는 활성화(`66`)와 낙하 판정(`70`)이 동일한 `close`·`empty` 경계를 써서 경계 부근 노이즈에 취약하다. | `[정적 확인]` | `Rule.__post_init__`을 `0 < self.close < self.opened <= 1`로 수정하고, 필요 시 해제/낙하 판정에 소폭의 값 히스테리시스(예: `close_off > close`, `empty_off < empty`)를 검토한다. |
| E-12 | P1 | C | `rby1_resfit/executor/episode_runner.py:217-227,305-310` | `zero_required` 위반 및 `invalid residual` 소프트웨어 불변식 오류가 1스텝 이후 발생 시 `F8` 에피소드로 은닉됨 | `217-227`은 0-보정 위반이나 오른팔/그리퍼 침범(`proposal[:7] != base[:7]` 등) 시 `Rejected`를 던진다. 그러나 `applied`가 비어 있지 않으면 `305-310`의 `except Rejected`에 잡혀 `outcome = "F8"` 에피소드로 정상 반환된다. 물리 안전 한계 위반(F8)이 아닌 코드/체크포인트 결함이 학습 리플레이에 보상 0 전이로 조용히 섞일 수 있다. | `[정적 확인]` | `217-227`의 내부 불변식 위반은 `Rejected` 대신 `SystemFault`(또는 `RuntimeError`)를 발생시켜 무효(`x`)·정지·중단으로 처리한다. |
| E-13 | P2 | C | `rby1_resfit/executor/episode_runner.py:142,173,191,236,272`, `rby1_resfit/executor/rby1_env.py:48,84,100` | `episode_runner.py`가 `time.monotonic()`을 직접 호출해 `Rby1Env`의 주입 시계(`clock`)와 불일치함 | `rby1_env.py:48,100`은 `Observation.timestamp = self.clock() - CAMERA_AGE`로 시계 주입을 지원하지만, `episode_runner.py`는 `time.monotonic()`을 직접 참조한다. 가짜 시계(예: `0.0` 시작)로 `Rby1Env`를 `collect()`에 연결하면 `age`가 시스템 업타임만큼 커져 즉시 `max_age` 위반으로 실패한다. | `[정적 확인]` | `collect()`가 `clock=getattr(env, "clock", time.monotonic)`을 사용하도록 통일한다. |

---

## 3. Pass 2 결과

해당 없음

---

## 4. 사양 재검토

1. **오른손 보드 지지 동작과 게이트 활성화 조건(`오른손 놓음`)의 충돌 가능성** (`stage_detector.py:66`, §2 태스크·Residual 사양)
   - 사양은 "오른손은 보드를 지지하는 동작을 한다"와 "게이트 자동 판정: 오른손 놓음 AND 왼손 쥠 AND 포트 근접"을 함께 규정한다. 구현은 `not active` 구간에서 `right > r.opened`를 요구하고, `active`가 된 뒤에는 오른손을 검사하지 않는다.
   - 만약 실기에서 오른손이 보드 가장자리를 **집어서(그리퍼 닫힘)** 지지하고, 그 동작이 왼손이 포트 근접(`near=0.05 m`)에 도달하기 전에 일어나면 게이트가 켜지지 않는다. 오른손 지지가 열린 그리퍼 접촉인지 파지인지 시연에서 확인하고, 파지라면 `phase == 3`(재파지 완료 확인) 이후 활성화 조건에서 `right > r.opened` 유지 여부를 재검토해야 한다.
2. **삽입 완료 후 그리퍼 개방/후퇴 시 자동 `F2`/`F4`와 운영자 성공(`1`) 입력의 시간 경합** (`episode_runner.py:297-298`, `stage_detector.py:69-74`, §2 보상·종료 사양)
   - 성공은 운영자 입력으로 판정하지만, 자동 낙하/이탈(`n_off = 5` ≈ 0.17 s)은 인간 반응 시간(0.3~0.5 s)보다 짧다. 시연/정책이 완전 체결 직후 그리퍼를 벌리거나 손을 떼면 운영자가 `1`을 누르기 전에 `F2`/`F4`로 종료·덮어쓰기될 수 있다. 체결 후 성공 입력까지 파지·위치를 유지하는 시연 규약을 명시하거나, 운영자 성공 입력과 자동 게이트 실패 간 우선순위 사양을 확정해야 한다.

---

## 5. 커버리지 표

| 체크리스트 항목 | 확인함/못함 | 방법 |
|---|---|---|
| `stage_detector.py` 게이트 조건(`close`, `opened`, `near`, `far`, `n_on`, `n_off`, `empty`)과 히스테리시스 | 확인함 | 정적 읽기 (`stage_detector.py`, `safety/config.py`, `configs/safety.yaml`, `episode_runner.py`) — E-01, E-05, E-06, E-11 지적 |
| 재파지 단계(`require_regrasp`, phase 0→1→2→3) 전이 논리 | 확인함 | 정적 읽기 (`stage_detector.py:41,53-68`, `episode_runner.py:116,153-156`, `precompute_base_actions.py:30`) — phase 2→3 전환 프레임 동작은 정상, E-01·E-05·사양 재검토 1 지적 |
| 그리퍼 값 방향(`1=열림, 0=닫힘`) 및 인덱스(`14=오른쪽, 15=왼쪽`) 일관성 (`stage_detector.py`, `rby1_env.py`, `precompute_base_actions.py`, `episode_runner.py`, `safety.yaml`) | 부분 확인 | 정적 읽기 — 첨부된 모듈 내부는 `1=열림, 0=닫힘` 및 `14=우, 15=좌`로 일관됨(E-08, E-10, E-07 지적). 단, 하드웨어/플러그인 경계(`hold_rby1.py`, `rby1-lerobot`, `pi05_client.py`)는 미첨부로 미확인 |
| 커넥터 낙하 감지(`F2`, `gate.empty`) | 확인함 | 정적 읽기 (`stage_detector.py:18-33,70-74`, `safety/config.py:155-159`, `configs/safety.yaml:33`, `precompute_base_actions.py:40-41`) — E-03, E-06, E-07 지적 |
| 게이트 활성화 시 chunk 재요청 및 `chunk_idx` 정합성 | 확인함 | 정적 읽기 (`episode_runner.py:164-198,256`, `session.py:135-139`, `precompute_base_actions.py:28-45,73`) — 정상 경로 재요청은 동작하나 `max_age` 경로 누적 pause 우회(E-02), `FullTaskPreview` `dx` 차원(E-09) 지적 |
| `safety.yaml` `gate` 로더 및 placeholder/null 거부 | 확인함 | 정적 읽기 (`safety/config.py:98-104,130-171`, `configs/safety.yaml:30-38`) — null 거부 정상, `empty: "off"` 허용(E-03) 및 `close == 0.0` 허용(E-11) 지적 |

---

## 6. 확인하지 못한 것과 이유

- **`rby1_resfit/robot/hold_rby1.py` 및 `rby1-lerobot` (`Rby1.get_observation`, `send_action`)**: 미첨부. 실제 RB-Y1 그리퍼 측정/명령 값이 정말 `1.0=열림, 0.0=닫힘`으로 정규화·클리핑되는지(E-10), `get_observation()`이 블로킹인지 비블로킹인지 및 `resfit_latest()` 텔레메트리 갱신 주기(E-01, E-04)를 확인하지 못함.
- **`rby1_resfit/executor/pi05_client.py`**: 미첨부. `JOINTS[14:16]`이 실제로 `("right_gripper_0", "left_gripper_0")` 순서인지, `ChunkPolicy.reset()`·`action()`·`latency` 갱신 구현 및 `PREFIX=20` 상수를 직접 확인하지 못함.
- **`rby1_resfit/executor/robot_run.py`**: 미첨부. `collect()`/`run_attempt()`/`retreat()`/`ready()` 호출 순서, `safety.yaml`의 `rule` 전달 여부, `zero` 단계에서 F8 처리 방식(E-12)을 확인하지 못함.
- **`rby1_resfit/safety/checks.py`**: 미첨부. `check()` 및 `check_reset()`의 `pause`·`age`·그리퍼 step 검사 구현을 확인하지 못함.
- **`rby1_resfit/data/qa_episodes.py`, `rby1_resfit/rl/train.py`, `rby1_resfit/rl/learner.py`**: 미첨부. `validate_episode()`의 `align_start_frame`/`demo_type` 검증과 `manifest.json`의 `alignment_rule`이 학습·스냅숏 검증에서 어떻게 대조되는지 확인하지 못함.
- **`rby1_resfit/tests/test_*.py`**: 미첨부. 기존 테스트의 import·fixture 패턴과 커버리지를 확인하지 못함.

---

## 7. 재현 테스트 코드

### E-01: 시작 시 무대기 `n_on`회 `env.observe()` 호출로 인한 `SystemFault`

- **기대 결과**: 정상 구현이라면 30 Hz 텔레메트리를 제공하는 `Rby1Env`에서 `collect()` 시작 루프가 `SystemFault` 없이 1스텝을 완료하고 `Episode`를 반환해야 한다. 현재 코드에서는 `collect()`가 `SystemFault("no fresh robot state with this observation")`를 발생시켜 테스트가 실패한다.

```python
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from rby1_resfit.executor.episode_runner import collect
from rby1_resfit.executor.pi05_client import CAMERAS, JOINTS
from rby1_resfit.executor.rby1_env import Rby1Env
from rby1_resfit.executor.stage_detector import Rule


class _FakeRobot30Hz:
    is_connected = True
    hold_time = 1.0

    def __init__(self):
        self._t0 = time.monotonic()
        self._last_cmd = None

    def get_observation(self):
        obs = {k: 0.0 for k in JOINTS[:14]}
        obs[JOINTS[14]] = 1.0  # right open
        obs[JOINTS[15]] = 0.2  # left holding (< close=0.3)
        for cam in CAMERAS:
            obs[cam] = np.zeros((224, 224, 3), dtype=np.uint8)
        return obs

    def resfit_latest(self):
        # 30 Hz telemetry counter (advances once per ~33.3 ms)
        count = int((time.monotonic() - self._t0) * 30.0) + 1
        zeros = np.zeros(26, dtype=np.float64)
        sample = SimpleNamespace(
            arrays={"position": zeros, "torque": zeros, "gravity": zeros, "current": zeros}
        )
        return sample, count

    def send_action(self, action):
        self._last_cmd = dict(action)

    def resfit_take_command(self, keys):
        return np.array([self._last_cmd[k] for k in keys], dtype=np.float64)

    def cancel(self):
        pass


class _FakeOperator:
    alive = True
    stopped = False
    quit = False
    on_stop = None

    def outcome(self):
        return ""


class TestE01UnpacedStartObserve(unittest.TestCase):
    def test_collect_start_gate_loop_should_not_fail_with_stale_count(self):
        env = Rby1Env(
            _FakeRobot30Hz(),
            _FakeOperator(),
            mock=True,
            allow_real=False,
            commands=True,
        )
        model = SimpleNamespace(
            arms=np.arange(10, 24),
            fk=lambda q, right=False: np.eye(4),
            features=lambda q, base, port, axes: (
                np.zeros(6, dtype=np.float32),
                np.zeros((7, 3), dtype=np.float32),
                np.eye(3, dtype=np.float32),
            ),
        )
        port = SimpleNamespace(id="port_0", error=lambda pose: np.zeros(6, dtype=np.float32))
        limits = SimpleNamespace(max_age=0.5, max_pause=0.5)
        policy = SimpleNamespace(reset=lambda: None, action=lambda s, imgs: s.copy(), latency=0.0)
        learner = SimpleNamespace(
            updates=0,
            config=SimpleNamespace(rotation_axes=(), scale=(0.002, 0.002, 0.003), clip_q=0.02),
        )
        with patch("rby1_resfit.executor.episode_runner.check"):
            ep = collect(
                env,
                policy,
                learner,
                model,
                port,
                limits,
                mode="base_only",
                rng=np.random.default_rng(0),
                episode_id="ep_e01",
                checkpoint_id="ckpt_0",
                max_steps=1,
                rule=Rule(n_on=3),
                real=False,
            )
        self.assertIsNotNone(ep)
        self.assertEqual(len(ep), 1)


if __name__ == "__main__":
    unittest.main()
```

### E-04: 리셋 경로(`retreat` → `move_joints` 및 `retreat` → `ready`)의 무대기 연속 `observe()`로 인한 `SystemFault`

- **기대 결과**: 정상 구현이라면 30 Hz 텔레메트리 환경에서 `env.retreat(...)`와 이어지는 `env.ready(...)`가 모두 `""`(정상 완료)를 반환해야 한다. 현재 코드에서는 두 테스트 모두 `SystemFault("no fresh robot state with this observation")`가 발생해 실패한다.

```python
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from rby1_resfit.executor.pi05_client import CAMERAS, JOINTS
from rby1_resfit.executor.rby1_env import Rby1Env


class _FakeRobot30Hz:
    is_connected = True
    hold_time = 1.0

    def __init__(self):
        self._t0 = time.monotonic()
        self._last_cmd = None

    def get_observation(self):
        obs = {k: 0.0 for k in JOINTS[:14]}
        obs[JOINTS[14]] = 1.0
        obs[JOINTS[15]] = 0.2
        for cam in CAMERAS:
            obs[cam] = np.zeros((224, 224, 3), dtype=np.uint8)
        return obs

    def resfit_latest(self):
        count = int((time.monotonic() - self._t0) * 30.0) + 1
        zeros = np.zeros(26, dtype=np.float64)
        sample = SimpleNamespace(
            arrays={"position": zeros, "torque": zeros, "gravity": zeros, "current": zeros}
        )
        return sample, count

    def send_action(self, action):
        self._last_cmd = dict(action)

    def resfit_take_command(self, keys):
        return np.array([self._last_cmd[k] for k in keys], dtype=np.float64)

    def cancel(self):
        pass


class _FakeOperator:
    alive = True
    stopped = False
    quit = False
    on_stop = None


class TestE04ResetBackToBackObserve(unittest.TestCase):
    def _make_env_and_mocks(self, port_z=0.0):
        env = Rby1Env(
            _FakeRobot30Hz(),
            _FakeOperator(),
            mock=True,
            allow_real=False,
            commands=True,
        )
        model = SimpleNamespace(
            fk=lambda q, right=False: np.eye(4),
            features=lambda q, state, port, axes: (
                np.zeros(6, dtype=np.float32),
                np.zeros((7, 3 + len(axes)), dtype=np.float32),
                np.eye(3, dtype=np.float32),
            ),
        )
        port = SimpleNamespace(
            error=lambda pose: np.array([0.0, 0.0, port_z, 0.0, 0.0, 0.0], dtype=np.float32)
        )
        limits = SimpleNamespace(
            left_min=np.array([-0.1, -0.1, -0.1]),
            left_max=np.array([0.1, 0.1, 0.1]),
        )
        return env, model, port, limits

    def test_retreat_calls_move_joints_without_system_fault(self):
        env, model, port, limits = self._make_env_and_mocks(port_z=0.0)
        with patch("rby1_resfit.executor.rby1_env.check_reset"):
            reason = env.retreat(model, port, limits, distance=0.03, speed=0.1)
        self.assertEqual(reason, "")

    def test_retreat_early_return_followed_by_ready_without_system_fault(self):
        # Already behind port mouth -> retreat returns "" right after observe()
        env, model, port, limits = self._make_env_and_mocks(port_z=-0.05)
        with patch("rby1_resfit.executor.rby1_env.check_reset"):
            self.assertEqual(env.retreat(model, port, limits, distance=0.03, speed=0.1), "")
            self.assertEqual(env.ready(model, limits, np.zeros(14), speed=0.1), "")


if __name__ == "__main__":
    unittest.main()
```

### E-10: 그리퍼 미세 오버슈트(`-0.0005`, `1.0005`)에 대한 `_validate()` 예외 발생

- **기대 결과**: 하위 어댑터(`hold_rby1.py`)가 클리핑을 보장하지 않는 경우, 미세한 엔코더 경계 오차(`-0.0005`, `1.0005`)로 시도가 중단되지 않아야 한다. 현재 코드에서는 `_validate()`가 `ValueError("Invalid gripper state")`를 발생시켜 테스트가 실패한다.

```python
import time
import unittest
from types import SimpleNamespace

import numpy as np

from rby1_resfit.executor.episode_runner import Observation, _validate
from rby1_resfit.executor.pi05_client import CAMERAS


class TestE10GripperBoundaryOvershoot(unittest.TestCase):
    def test_validate_tolerates_minor_gripper_encoder_overshoot(self):
        model = SimpleNamespace(arms=np.arange(10, 24))
        q = np.zeros(26, dtype=np.float64)
        images = {cam: np.zeros((224, 224, 3), dtype=np.uint8) for cam in CAMERAS}
        for right, left in ((1.0005, 0.2), (0.9, -0.0005)):
            state = np.zeros(16, dtype=np.float32)
            state[14], state[15] = right, left
            obs = Observation(
                state=state,
                images=images,
                q=q,
                torque=q,
                gravity=q,
                current=q,
                timestamp=time.monotonic(),
            )
            # 현재 구현은 ValueError("Invalid gripper state")를 발생시켜 실패함
            _validate(obs, model)


if __name__ == "__main__":
    unittest.main()
```

